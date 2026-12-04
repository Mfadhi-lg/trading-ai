"""Exact finite historical scope, separate from routine historical allowance."""
from ...core.host_policy import canonical_host, policy_for
from ..availability import parse_utc
from ..download.transport import bse_announcement_destination


def require_bse_campaign_window(campaign, now, *, minimum_remaining_seconds=0):
    instant = parse_utc(now)
    starts = parse_utc(campaign['starts_at_utc'])
    ends = parse_utc(campaign['expires_at_utc'])
    if not starts <= instant < ends or (ends - instant).total_seconds() < minimum_remaining_seconds:
        raise ValueError('BSE campaign is outside its authorized execution window')


def validate_campaign(conn, campaign, *, now):
    version = campaign.get('version')
    if version not in (1, 2) or not campaign.get('campaign_id'):
        raise ValueError('Unknown finite download campaign')
    if parse_utc(now)>=parse_utc(campaign['expires_at_utc']):raise ValueError('Campaign expired')
    jobs=campaign['jobs']
    if version == 1 and (not 1<=len(jobs)<=10 or campaign.get('max_requests')!=len(jobs)):
        raise ValueError('Campaign must contain 1–10 exact requests')
    if version == 2 and (len(jobs), campaign.get('max_requests'), campaign.get('max_redirects')) != (1, 2, 1):
        raise ValueError('BSE campaign requires one exact job and up to two HTTP hops')
    if version == 2:
        require_bse_campaign_window(campaign, now)
    if campaign.get('max_response_bytes')!=10485760 or (version == 1 and campaign.get('max_redirects')!=0):
        raise ValueError('Campaign transport limits changed')
    ids=[];urls=set();artifacts=set()
    for selected in jobs:
        row=conn.execute('SELECT * FROM artifact_download_queue q JOIN document_artifacts a USING(artifact_id) WHERE q.download_job_id=?',
                         (selected['download_job_id'],)).fetchone()
        if row is None or any(row[k]!=selected[k] for k in
            ('download_job_id','artifact_id','company_id','requested_url','target_host','period_end')):
            raise ValueError('Canonical campaign URL/company/period identity changed')
        if canonical_host(row['requested_url'])!=row['target_host'] or policy_for(row['requested_url']).blocked:
            raise ValueError('Campaign publisher/URL not permitted')
        if version == 2:
            destination = bse_announcement_destination(row['requested_url'])
            if (destination is None or destination != selected.get('redirect_destination')
                    or row['artifact_type'] != 'presentation'):
                raise ValueError('BSE campaign destination or presentation identity differs')
            if (row['status'] != 'RETRYABLE_FAILURE'
                    or row['attempt_count'] != selected.get('attempt_count')
                    or not row['next_attempt_at_utc']
                    or parse_utc(row['next_attempt_at_utc']) != parse_utc(selected['next_attempt_at_utc'])
                    or parse_utc(now) < parse_utc(row['next_attempt_at_utc'])
                    or row['lease_owner'] is not None or row['lease_expires_at_utc'] is not None):
                raise ValueError('BSE campaign retry state or eligibility differs')
        if row['download_job_id'] in ids or row['requested_url'] in urls or row['artifact_id'] in artifacts:
            raise ValueError('Campaign contains duplicate work')
        ids.append(row['download_job_id']);urls.add(row['requested_url']);artifacts.add(row['artifact_id'])
    return tuple(ids)
