import pytest

from sweeparr.domain import (
    Check,
    Confidence,
    Evaluation,
    LocalMedia,
    Offer,
    Res,
    ServiceSettings,
    Verdict,
)
from sweeparr.rules import evaluate, res_from_width

SERVICES = {
    "netflix": ServiceSettings("netflix", "Netflix", True, "yes", True),
    "prime_video": ServiceSettings("prime_video", "Prime Video", True, "usually", False),
    "hot": ServiceSettings("hot", "HOT", False, "yes", False),
    "unk": ServiceSettings("unk", "Unk", True, "unknown", False),
}


def local(res=Res.HD, hdr=False):
    return LocalMedia(res=res, hdr=hdr, size_bytes=1, local_hebrew_subs=None)


def offer(service_id="netflix", presentation=Res.HD, hdr=None, subs=("he",), monetization="FLATRATE", seasons=None):
    return Offer(
        service_id=service_id,
        monetization=monetization,
        presentation=presentation,
        hdr=hdr,
        subtitle_langs=None if subs is None else list(subs),
        url=None,
        seasons=seasons,
    )


def run(loc, offers, **kw):
    return evaluate(loc, offers, SERVICES, **kw)


def check(ev: Evaluation, name: str) -> Check:
    return next(c for c in ev.checks if c.name == name)


def test_no_offers_not_candidate():
    assert run(local(), []).verdict == Verdict.NOT_CANDIDATE


def test_unsubscribed_service_ignored():
    assert run(local(), [offer("hot")]).verdict == Verdict.NOT_CANDIDATE


def test_unknown_service_ignored():
    assert run(local(), [offer("nope")]).verdict == Verdict.NOT_CANDIDATE


def test_rent_offer_ignored():
    assert run(local(), [offer(monetization="RENT")]).verdict == Verdict.NOT_CANDIDATE


def test_hd_local_hd_stream_hebrew_listed_remove():
    ev = run(local(), [offer()])
    assert ev.verdict == Verdict.REMOVE
    assert all(c.confidence == Confidence.VERIFIED for c in ev.checks)
    assert ev.reason == "Streaming on Netflix at equal or better quality with Hebrew subtitles"
    assert ev.offer is not None and ev.offer.service_id == "netflix"


def test_uhd_local_hd_stream_keep():
    ev = run(local(Res.UHD), [offer(presentation=Res.HD)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "quality").confidence == Confidence.FAIL


def test_unknown_presentation_keep():
    ev = run(local(), [offer(presentation=None)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "quality").confidence == Confidence.UNKNOWN


def test_hdr_local_uhd_netflix_implied_likely():
    ev = run(local(Res.UHD, hdr=True), [offer(presentation=Res.UHD, hdr=None, subs=["he"])])
    assert ev.verdict == Verdict.LIKELY
    assert check(ev, "hdr").confidence == Confidence.ASSUMED


def test_hdr_local_uhd_prime_not_implied_keep():
    ev = run(local(Res.UHD, hdr=True), [offer("prime_video", Res.UHD, hdr=None)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "hdr").confidence == Confidence.FAIL


def test_hdr_local_offer_explicit_hdr_remove():
    ev = run(local(Res.UHD, hdr=True), [offer(presentation=Res.UHD, hdr=True)])
    assert ev.verdict == Verdict.REMOVE


def test_hdr_local_offer_explicit_no_hdr_keep():
    ev = run(local(Res.UHD, hdr=True), [offer(presentation=Res.UHD, hdr=False)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "hdr").confidence == Confidence.FAIL


def test_hdr_local_hd_stream_hdr_unknown_is_fail_not_assumed():
    # HD presentation does not imply HDR even on Netflix; also quality fails.
    ev = run(local(Res.HD, hdr=True), [offer(presentation=Res.HD, hdr=None)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "hdr").confidence == Confidence.FAIL


def test_hdr_unknown_presentation_unknown():
    ev = run(local(Res.HD, hdr=True), [offer(presentation=None, hdr=None)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "hdr").confidence == Confidence.UNKNOWN


def test_subs_listed_without_hebrew_keep():
    ev = run(local(), [offer(subs=["en", "ar"])])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "subtitles").confidence == Confidence.FAIL


def test_subs_empty_list_is_fail_not_default():
    ev = run(local(), [offer(subs=[])])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "subtitles").confidence == Confidence.FAIL


def test_subs_missing_default_yes_verified():
    ev = run(local(), [offer(subs=None)])
    assert ev.verdict == Verdict.REMOVE
    assert check(ev, "subtitles").confidence == Confidence.VERIFIED


def test_subs_missing_default_usually_likely():
    ev = run(local(), [offer("prime_video", subs=None)])
    assert ev.verdict == Verdict.LIKELY
    assert check(ev, "subtitles").confidence == Confidence.ASSUMED


def test_subs_missing_default_unknown_keep():
    ev = run(local(), [offer("unk", subs=None)])
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "subtitles").confidence == Confidence.UNKNOWN


def test_iw_code_counts_as_hebrew():
    assert run(local(), [offer(subs=["IW"])]).verdict == Verdict.REMOVE


def test_season_not_carried_not_candidate():
    ev = run(local(), [offer(seasons={1, 2, 3})], season=4)
    assert ev.verdict == Verdict.NOT_CANDIDATE


def test_season_carried_verified():
    ev = run(local(), [offer(seasons={1, 2, 3})], season=2)
    assert ev.verdict == Verdict.REMOVE
    assert check(ev, "season").confidence == Confidence.VERIFIED


def test_season_unknown_keep():
    ev = run(local(), [offer(seasons=None)], season=2)
    assert ev.verdict == Verdict.KEEP
    assert check(ev, "season").confidence == Confidence.UNKNOWN


def test_no_season_check_for_movies():
    ev = run(local(), [offer()])
    assert all(c.name != "season" for c in ev.checks)


def test_best_offer_wins():
    ev = run(local(), [offer("prime_video", subs=None), offer("netflix")])
    assert ev.verdict == Verdict.REMOVE
    assert ev.offer.service_id == "netflix"


def test_tie_prefers_higher_presentation():
    ev = run(local(), [offer("netflix", Res.HD), offer("prime_video", Res.UHD, subs=["he"])])
    assert ev.verdict == Verdict.REMOVE
    assert ev.offer.service_id == "prime_video"


def test_user_confirmed_upgrades_likely():
    ev = run(local(), [offer("prime_video", subs=None)], user_confirmed=True)
    assert ev.verdict == Verdict.REMOVE
    assert ev.reason == "confirmed by you"
    c = check(ev, "subtitles")
    assert c.confidence == Confidence.VERIFIED and c.reason == "confirmed by you"
    assert all(c.confidence == Confidence.VERIFIED for c in ev.checks)


def test_user_confirmed_does_not_upgrade_keep():
    ev = run(local(), [offer(subs=["en"])], user_confirmed=True)
    assert ev.verdict == Verdict.KEEP


def test_user_confirmed_does_not_mutate_unconfirmed_result():
    offers = [offer("prime_video", subs=None)]
    assert run(local(), offers).verdict == Verdict.LIKELY
    run(local(), offers, user_confirmed=True)
    assert run(local(), offers).verdict == Verdict.LIKELY


def test_unmanaged_keep():
    ev = run(local(), [offer()], managed=False)
    assert ev.verdict == Verdict.KEEP
    assert ev.reason == "not managed by Radarr/Sonarr"
    assert check(ev, "managed").confidence == Confidence.FAIL


def test_unmanaged_not_candidate_stays_not_candidate():
    assert run(local(), [], managed=False).verdict == Verdict.NOT_CANDIDATE


def test_unmanaged_blocks_user_confirmed():
    ev = run(local(), [offer("prime_video", subs=None)], managed=False, user_confirmed=True)
    assert ev.verdict == Verdict.KEEP


def test_never_suggest_keep():
    ev = run(local(), [offer()], never_suggest=True)
    assert ev.verdict == Verdict.KEEP
    assert ev.reason == "never suggest"


def test_never_suggest_not_candidate_stays():
    assert run(local(), [], never_suggest=True).verdict == Verdict.NOT_CANDIDATE


def test_never_suggest_blocks_user_confirmed():
    ev = run(local(), [offer("prime_video", subs=None)], never_suggest=True, user_confirmed=True)
    assert ev.verdict == Verdict.KEEP


def test_keep_reason_is_first_non_verified():
    ev = run(local(Res.UHD), [offer(presentation=Res.HD, subs=["en"])])
    assert ev.reason == check(ev, "quality").reason


@pytest.mark.parametrize(
    "width,expected",
    [(3840, Res.UHD), (3200, Res.UHD), (1920, Res.HD), (1280, Res.HD), (1200, Res.HD), (720, Res.SD)],
)
def test_res_from_width(width, expected):
    assert res_from_width(width) == expected
