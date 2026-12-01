"""Pure rule engine: decides whether local media can be removed. No I/O."""

from dataclasses import replace
from datetime import datetime, timedelta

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

_V, _A, _U, _F = Confidence.VERIFIED, Confidence.ASSUMED, Confidence.UNKNOWN, Confidence.FAIL
_VERDICT_RANK = {Verdict.REMOVE: 2, Verdict.LIKELY: 1, Verdict.KEEP: 0, Verdict.NOT_CANDIDATE: -1}
CONFIRMED = "confirmed by you"
NOT_MANAGED = "not managed by Radarr/Sonarr"
NEVER_SUGGEST = "never suggest"
SUBTITLE_RULE = "subtitles"
STREAMING_RULE = "streaming"
_HEBREW_LANG_NAMES = frozenset({"hebrew"})
_HEBREW_AUDIO_CODES = frozenset({"he", "iw", "heb"})


def res_from_width(width: int) -> Res:
    if width >= 3200:
        return Res.UHD
    if width >= 1200:
        return Res.HD
    return Res.SD


def _quality(local: LocalMedia, offer: Offer) -> Check:
    if offer.presentation is None:
        return Check("quality", _U, "stream quality unknown")
    if offer.presentation >= local.res:
        return Check("quality", _V, f"stream is {offer.presentation.name}, local is {local.res.name}")
    return Check("quality", _F, f"quality loss: stream is {offer.presentation.name}, local is {local.res.name}")


def _hdr(local: LocalMedia, offer: Offer, service: ServiceSettings) -> Check:
    if not local.hdr:
        return Check("hdr", _V, "local file is not HDR")
    if offer.hdr is True:
        return Check("hdr", _V, "stream is HDR")
    if offer.hdr is False:
        return Check("hdr", _F, "stream is not HDR")
    if offer.presentation == Res.UHD and service.uhd_implies_hdr:
        return Check("hdr", _A, f"{service.name} UHD usually includes HDR")
    if offer.presentation is None:
        return Check("hdr", _U, "stream HDR unknown")
    return Check("hdr", _F, "stream HDR not confirmed")


def _subtitles(offer: Offer, service: ServiceSettings, codes: frozenset[str]) -> Check:
    langs = offer.subtitle_langs
    if langs is None:
        default = service.hebrew_default
        if default == "yes":
            return Check("subtitles", _V, f"{service.name} always has Hebrew subtitles")
        if default == "usually":
            return Check("subtitles", _A, f"{service.name} usually has Hebrew subtitles")
        return Check("subtitles", _U, "Hebrew subtitles unknown")
    wanted = {c.lower() for c in codes}
    if any(lang.lower() in wanted for lang in langs):
        return Check("subtitles", _V, "Hebrew subtitles listed")
    return Check("subtitles", _F, "no Hebrew subtitles listed")


def _season(offer: Offer, season: int) -> Check:
    if offer.seasons is None:
        return Check("season", _U, "seasons carried unknown")
    return Check("season", _V, f"season {season} available")


def _offer_verdict(checks: list[Check]) -> Verdict:
    confs = {c.confidence for c in checks}
    if _F in confs or _U in confs:
        return Verdict.KEEP
    if _A in confs:
        return Verdict.LIKELY
    return Verdict.REMOVE


def _first_reason(checks: list[Check]) -> str | None:
    for c in checks:
        if c.confidence != _V:
            return c.reason
    return None


def evaluate(
    local: LocalMedia,
    offers: list[Offer],
    services: dict[str, ServiceSettings],
    *,
    season: int | None = None,
    managed: bool = True,
    user_confirmed: bool = False,
    never_suggest: bool = False,
    subtitle_lang_codes: frozenset[str] = frozenset({"he", "iw", "heb"}),
) -> Evaluation:
    usable: list[tuple[Offer, ServiceSettings]] = []
    for o in offers:
        svc = services.get(o.service_id)
        if svc is None or not svc.subscribed or o.monetization != "FLATRATE":
            continue
        if season is not None and o.seasons is not None and season not in o.seasons:
            continue
        usable.append((o, svc))

    if not usable:
        return Evaluation(Verdict.NOT_CANDIDATE, None, [], "Not available on a subscribed service")

    best: tuple[tuple[int, int], Offer, ServiceSettings, list[Check], Verdict] | None = None
    for o, svc in usable:
        checks = [Check("availability", _V, f"Streaming on {svc.name}")]
        if season is not None:
            checks.append(_season(o, season))
        checks.append(_quality(local, o))
        checks.append(_hdr(local, o, svc))
        checks.append(_subtitles(o, svc, subtitle_lang_codes))
        verdict = _offer_verdict(checks)
        key = (_VERDICT_RANK[verdict], -1 if o.presentation is None else int(o.presentation))
        if best is None or key > best[0]:
            best = (key, o, svc, checks, verdict)

    assert best is not None
    _, offer, svc, checks, verdict = best

    if managed:
        checks.append(Check("managed", _V, "managed by Radarr/Sonarr"))
    else:
        checks.append(Check("managed", _F, NOT_MANAGED))

    if never_suggest:
        return Evaluation(Verdict.KEEP, offer, checks, NEVER_SUGGEST)
    if not managed:
        return Evaluation(Verdict.KEEP, offer, checks, NOT_MANAGED)

    if user_confirmed and verdict == Verdict.LIKELY:
        checks = [
            replace(c, confidence=_V, reason=CONFIRMED) if c.confidence == _A else c for c in checks
        ]
        return Evaluation(Verdict.REMOVE, offer, checks, CONFIRMED)

    if verdict == Verdict.REMOVE:
        reason = f"Streaming on {svc.name} at equal or better quality with Hebrew subtitles"
    else:
        reason = _first_reason(checks) or ""
    return Evaluation(verdict, offer, checks, reason)


def _keep(reason: str) -> Evaluation:
    return Evaluation(Verdict.NOT_CANDIDATE, None, [], reason)


def evaluate_subtitle_age(
    *,
    local: LocalMedia | None,
    added: datetime | None,
    now: datetime,
    days: int,
    original_language: str | None,
    bazarr_hebrew: bool | None,
    bazarr_connected: bool,
) -> Evaluation:
    """Movie in library > `days` with no Hebrew subtitles. Missing data = keep."""
    if local is None:
        return _keep("Hebrew subtitles unknown")

    audio = local.audio_langs
    if original_language in _HEBREW_LANG_NAMES or (
        audio is not None and any(a.lower() in _HEBREW_AUDIO_CODES for a in audio)
    ):
        return _keep("Hebrew-language movie")
    if original_language is None and audio is None:
        return _keep("Language unknown")

    if local.local_hebrew_subs is True:
        return _keep("Hebrew subtitles present")
    if local.local_hebrew_subs is None:
        return _keep("Hebrew subtitles unknown")
    if bazarr_connected:
        if bazarr_hebrew is True:
            return _keep("Bazarr reports Hebrew subtitles")
        if bazarr_hebrew is None:
            return _keep("Hebrew subtitles unknown")

    if added is None:
        return _keep("Added date unknown")
    age = (now - added).days
    if now - added <= timedelta(days=days):
        return _keep(f"In library {age} of {days} days")

    reason = f"No Hebrew subtitles after {days} days"
    return Evaluation(Verdict.REMOVE, None, [Check("subtitles", _V, reason)], reason)


def combine(streaming: Evaluation, subtitle: Evaluation | None) -> tuple[Evaluation, list[str]]:
    """Merge streaming and subtitle verdicts; returns (result, matched rule names)."""
    if subtitle is None or streaming.reason in (NEVER_SUGGEST, NOT_MANAGED):
        matched = [STREAMING_RULE] if streaming.verdict in (Verdict.REMOVE, Verdict.LIKELY) else []
        return streaming, matched

    matched = [
        name
        for name, ev in ((STREAMING_RULE, streaming), (SUBTITLE_RULE, subtitle))
        if ev.verdict in (Verdict.REMOVE, Verdict.LIKELY)
    ]
    if len(matched) == 2:
        best = streaming if _VERDICT_RANK[streaming.verdict] >= _VERDICT_RANK[subtitle.verdict] else subtitle
        reason = streaming.reason + "; " + subtitle.reason
        return Evaluation(best.verdict, streaming.offer, streaming.checks + subtitle.checks, reason), matched
    if _VERDICT_RANK[subtitle.verdict] > _VERDICT_RANK[streaming.verdict]:
        return subtitle, matched
    return streaming, matched
