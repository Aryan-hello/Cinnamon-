"""Pure request recognition and validation for Cinnamon's trusted actions.

Nothing in this module contacts Discord, Gemini, or storage.  A proposal is
untrusted data, not authorization: the Discord adapter must validate the real
requester, member evidence, permissions, and confirmation before execution.
Only a current human request may be parsed; never pass model replies, channel
history, quoted examples, or external documents back into this parser.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
import re
from difflib import SequenceMatcher, get_close_matches
from types import MappingProxyType
from typing import Mapping, Sequence


MAX_CATNIP = 1_000_000
MAX_TIMEOUT_SECONDS = 86_400
CONFIRM_SECONDS = 60
SOURCE_MAX_AGE_SECONDS = 300
RECEIPT_RETENTION_SECONDS = 30 * 24 * 60 * 60


class ActionValidationError(ValueError):
    """A safe explanation of an invalid or unsupported action request."""

    def __init__(self, message: str, *, code: str = "invalid_request") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ActionProposal:
    action: str
    target_user_id: int
    amount: int = 0
    seconds: int = 0
    target_role_id: int = 0


@dataclass(frozen=True)
class ActionBatch:
    actions: tuple[ActionProposal, ...]
    # Explicit chained requests are reviewed as action plans, even when each
    # individual step would otherwise be low-risk and immediate.
    is_plan: bool = False


@dataclass(frozen=True)
class ActionSpec:
    permission: str
    confirmation_required: bool = True


ACTION_REGISTRY: Mapping[str, ActionSpec] = MappingProxyType({
    "economy.add_catnip": ActionSpec("administrator"),
    "economy.remove_catnip": ActionSpec("administrator"),
    "economy.add_catnip_role": ActionSpec("administrator"),
    "moderation.timeout": ActionSpec("moderate_members"),
    "moderation.remove_timeout": ActionSpec("moderate_members"),
    "moderation.kick": ActionSpec("kick_members"),
    "moderation.ban": ActionSpec("ban_members"),
    "roles.add": ActionSpec("manage_roles", confirmation_required=False),
    "hangry.role_game": ActionSpec("hangry_runner", confirmation_required=False),
    "hangry.role_preview": ActionSpec("hangry_runner", confirmation_required=False),
    "hangry.role_schedule": ActionSpec("hangry_runner", confirmation_required=False),
    "hangry.cancel": ActionSpec("hangry_runner", confirmation_required=False),
    "hangry.prize_set": ActionSpec("hangry_runner", confirmation_required=False),
    "actions.history": ActionSpec("moderator", confirmation_required=False),
    "actions.undo_last": ActionSpec("moderator"),
})


@dataclass(frozen=True)
class TrustedRequest:
    """Discord-supplied source metadata, kept separate from proposed arguments."""

    guild_id: int
    channel_id: int
    source_id: int
    requester_id: int
    created_at: float

    @property
    def receipt_id(self) -> str:
        return f"{self.guild_id}:{self.channel_id}:{self.source_id}"


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def validate_request(request: TrustedRequest, *, now: float) -> TrustedRequest:
    """Reject stale/replayed sources before creating a confirmation.

    Authorization is deliberately absent here.  Callers must obtain every
    identifier and timestamp from the Discord event, not proposed arguments.
    """
    if type(request) is not TrustedRequest or not all(
        _positive_id(value) for value in (
            request.guild_id, request.channel_id, request.source_id,
            request.requester_id,
        )
    ):
        raise ActionValidationError("This request has no valid Discord source.",
                                    code="invalid_source")
    if (type(request.created_at) not in (int, float)
            or type(now) not in (int, float)
            or not math.isfinite(request.created_at) or not math.isfinite(now)):
        raise ActionValidationError("This request has no valid timestamp.",
                                    code="invalid_source")
    age = now - request.created_at
    if age < 0 or age > SOURCE_MAX_AGE_SECONDS:
        raise ActionValidationError("That request expired. Please send a new request.",
                                    code="expired_source")
    return request


def validate_proposal(proposal: ActionProposal) -> ActionProposal:
    """Validate the closed, typed action shape before any Discord side effect."""
    if type(proposal) is not ActionProposal:
        raise ActionValidationError("An action must use the supported typed proposal.",
                                    code="invalid_proposal")
    if type(proposal.action) is not str or proposal.action not in ACTION_REGISTRY:
        raise ActionValidationError("That action is not supported in conversation.",
                                    code="unsupported_action")
    if not _positive_id(proposal.target_user_id):
        raise ActionValidationError("Choose a valid member of this server.",
                                    code="invalid_target")
    if (type(proposal.amount) is not int or type(proposal.seconds) is not int
            or type(proposal.target_role_id) is not int):
        raise ActionValidationError("Action arguments must use whole numbers.",
                                    code="invalid_arguments")
    if proposal.action == "economy.add_catnip_role":
        if (not 1 <= proposal.amount <= MAX_CATNIP or proposal.seconds != 0
                or not _positive_id(proposal.target_role_id)):
            raise ActionValidationError("Choose one server role and a Catnip amount from 1–1,000,000.",
                                        code="invalid_role_grant")
    elif proposal.action.startswith("economy."):
        if not 1 <= proposal.amount <= MAX_CATNIP or proposal.seconds != 0 or proposal.target_role_id != 0:
            raise ActionValidationError("Chat adjustments must be 1–1,000,000 Catnip, with no duration or role.",
                                        code="invalid_amount")
    elif proposal.action == "moderation.timeout":
        if not 1 <= proposal.seconds <= MAX_TIMEOUT_SECONDS or proposal.amount != 0 or proposal.target_role_id != 0:
            raise ActionValidationError("Chat timeouts must be 1 second–24 hours, with no currency amount or role.",
                                        code="invalid_duration")
    elif proposal.action in ("moderation.remove_timeout", "moderation.kick", "moderation.ban"):
        if proposal.amount != 0 or proposal.seconds != 0 or proposal.target_role_id != 0:
            raise ActionValidationError("This moderation action takes no extra arguments.",
                                        code="invalid_arguments")
    elif proposal.action == "roles.add":
        if proposal.amount != 0 or proposal.seconds != 0 or not _positive_id(proposal.target_role_id):
            raise ActionValidationError("Choose one valid role and member.",
                                        code="invalid_role")
    elif proposal.action in ("hangry.role_game", "hangry.role_preview"):
        if (not 0 <= proposal.amount <= 200000 or proposal.seconds != 0
                or not _positive_id(proposal.target_role_id)):
            raise ActionValidationError("Choose one server role and a prize from 0–200,000 Catnip.",
                                        code="invalid_game")
    elif proposal.action == "hangry.role_schedule":
        if (not 0 <= proposal.amount <= 200000 or not 60 <= proposal.seconds <= 86400
                or not _positive_id(proposal.target_role_id)):
            raise ActionValidationError("Schedule Hangry Games 1 minute–24 hours ahead, with a prize up to 200,000 Catnip.",
                                        code="invalid_schedule")
    elif proposal.action == "hangry.prize_set":
        if not 0 <= proposal.amount <= 200000 or proposal.seconds != 0 or proposal.target_role_id != 0:
            raise ActionValidationError("Choose a winner prize from 0–200,000 Catnip.", code="invalid_prize")
    elif proposal.action == "hangry.cancel":
        if proposal.amount != 0 or proposal.seconds != 0 or proposal.target_role_id != 0:
            raise ActionValidationError("Cancelling Hangry Games takes no extra arguments.", code="invalid_arguments")
    elif proposal.action in ("actions.history", "actions.undo_last"):
        if proposal.amount != 0 or proposal.seconds != 0 or proposal.target_role_id != 0:
            raise ActionValidationError("Action history requests take no extra arguments.",
                                        code="invalid_arguments")
    return proposal


def requires_confirmation(proposal: ActionProposal, *, role_permissions: int = 0) -> bool:
    """Policy thresholds: low-risk changes are direct; destructive actions always confirm."""
    validate_proposal(proposal)
    if proposal.action == "economy.add_catnip":
        return proposal.amount >= 5000
    if proposal.action == "economy.remove_catnip":
        return True
    if proposal.action == "moderation.timeout":
        return proposal.seconds >= 15 * 60
    if proposal.action == "roles.add":
        return int(role_permissions) != 0
    if proposal.action.startswith("hangry.") or proposal.action == "actions.history":
        return False
    if proposal.action in ("moderation.kick", "moderation.ban"):
        return True
    return True


def action_risk_level(proposals: ActionProposal | ActionBatch | Sequence[ActionProposal],
                      *, role_permissions: Mapping[int, int] | None = None) -> str:
    """Classify a validated request for its confirmation preview.

    This is presentation/policy metadata, never authorization. The Discord
    adapter must still re-check permissions and hierarchy at execution time.
    """
    if isinstance(proposals, ActionProposal):
        items = (proposals,)
    elif isinstance(proposals, ActionBatch):
        items = proposals.actions
    else:
        items = tuple(proposals)
    if not items:
        return "low"
    for item in items:
        validate_proposal(item)

    total_catnip = sum(item.amount for item in items
                       if item.action == "economy.add_catnip")
    destructive = sum(item.action in ("moderation.kick", "moderation.ban")
                      for item in items)
    if destructive >= 3 or total_catnip >= 100_000:
        return "critical"
    if (total_catnip >= 50_000 or destructive
            or any(item.action == "moderation.timeout"
                   and item.seconds >= 12 * 60 * 60 for item in items)):
        return "high"
    if any(requires_confirmation(
            item,
            role_permissions=(role_permissions or {}).get(item.target_role_id, 0))
           for item in items):
        return "elevated"
    return "low"


def requires_strong_confirmation(
        proposals: ActionProposal | ActionBatch | Sequence[ActionProposal]) -> bool:
    """Require a deliberate second click for high-impact or mass-destructive work."""
    if isinstance(proposals, ActionProposal):
        items = (proposals,)
    elif isinstance(proposals, ActionBatch):
        items = proposals.actions
    else:
        items = tuple(proposals)
    if not items:
        return False
    for item in items:
        validate_proposal(item)
    total_catnip = sum(item.amount for item in items
                       if item.action == "economy.add_catnip")
    destructive = sum(item.action in ("moderation.kick", "moderation.ban")
                      for item in items)
    return total_catnip >= 50_000 or destructive >= 3


_FLAGS = re.IGNORECASE | re.ASCII
_MENTION = r"<@!?[0-9]{15,22}>"
_RELATIVE = r"(?:this|that)\s+(?:member|user|person)"
_MOD_TARGET = rf"(?:{_MENTION}|{_RELATIVE})"
_QUANTITY = r"[+-]?(?:[0-9]+(?:,[0-9]{3})*|[0-9]+(?:\.[0-9]+)?)(?:[kKmM])?"
_END = r"\s*[.!?]?\s*"
_UNIT = r"(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d)"
_DURATION_QUANTITY = r"[0-9]+"
_TIMEOUT = re.compile(
    rf"(?:mute|timeout|time\s+out)\s+(?P<target>{_MOD_TARGET})\s+"
    rf"(?:for\s+)?(?P<quantity>{_DURATION_QUANTITY})\s*(?P<unit>{_UNIT}){_END}", _FLAGS)
_UNTIMEOUT = re.compile(
    rf"(?:unmute|untimeout|remove\s+(?:the\s+)?timeout(?:\s+from)?)\s+"
    rf"(?P<target>{_MOD_TARGET}){_END}", _FLAGS)
_ADD = re.compile(
    rf"(?:add|give)\s+(?P<amount>{_QUANTITY})\s*(?:catnip\s*)?to\s+"
    rf"(?P<target>{_MENTION}){_END}", _FLAGS)
_GIVE = re.compile(
    rf"give\s+(?P<target>{_MENTION}|me)\s+(?P<amount>{_QUANTITY})\s+catnip{_END}",
    _FLAGS)
_REMOVE = re.compile(
    rf"(?:remove|take)\s+(?P<amount>{_QUANTITY})\s*(?:catnip\s*)?from\s+"
    rf"(?P<target>{_MENTION}){_END}", _FLAGS)
_ACTION_LIKE = re.compile(
    r"^(?:mute\b|timeout\b|time\s+out\b|unmute\b|untimeout\b|"
    r"remove\s+(?:the\s+)?timeout\b|kick\b|ban\b|purge\b|"
    r"(?:add|give|remove|take|assign)\b[^\n]*(?:\bcatnip\b|\brole\b|<@!?[0-9]{15,22}>|<@&[0-9]{15,22}>)|"
    r"delete\b[^\n]*\bchannel\b|lock\b[^\n]*\bchannel\b|"
    r"start\s+(?:(?:a|the)\s+)?hangry\s*games?\b|"
    r"(?:schedule|preview|cancel|set)\b[^\n]*\bhangry\s*games?\b|"
    r"how\s+many\b[^\n]*\b(?:join|play)\b[^\n]*(?:<@&[0-9]{15,22}>|[a-z0-9 _-]+\s+role)|"
    r"undo\b|reverse\b|revert\b|(?:show|view|check)\b[^\n]*\baction\s+history\b|(?:show|view|check)\b[^\n]*\brecent\s+actions\b)", _FLAGS)



def _wake_text(text: str) -> str:
    text = text.strip()
    text = re.sub(
        r"^(?:(?:hey|hi|hello|yo|please)[,! ]+)?cinnamon\b\s*[,!:.]?\s*",
        "", text, count=1, flags=_FLAGS)
    text = re.sub(
        r"^(?:(?:could|can|would|will)\s+you\s+(?:please\s+)?|"
        r"would\s+you\s+mind\s+|please\s+)",
        "", text, count=1, flags=_FLAGS)
    return text.strip()


def _number(text: str, *, limit: int, label: str) -> int:
    raw = text.strip()
    suffix = raw[-1:].lower() if raw[-1:].lower() in {"k", "m"} else ""
    number = raw[:-1] if suffix else raw
    valid_number = (
        re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", number) if suffix
        else (re.fullmatch(r"[0-9]+", number)
              or re.fullmatch(r"[1-9][0-9]{0,2}(?:,[0-9]{3})+", number))
    )
    if not valid_number:
        raise ActionValidationError(f"Use a positive whole {label}; decimals require a k/m shorthand and commas must group thousands.",
                                    code="invalid_number")
    try:
        value = Decimal(number.replace(",", ""))
        value *= 1000 if suffix == "k" else 1_000_000 if suffix == "m" else 1
    except InvalidOperation:
        raise ActionValidationError(f"The {label} is invalid.", code="invalid_number")
    if value != value.to_integral_value() or not 1 <= value <= limit:
        raise ActionValidationError(f"The {label} is outside the supported chat limit.",
                                    code="invalid_number")
    return int(value)


def parse_amount_amendment(text: str) -> int | None:
    """Parse a short follow-up amount correction; context validation happens in the runtime."""
    clean = _wake_text(text)
    match = re.fullmatch(
        rf"(?:actually\s*,?\s*)?(?:make|set|change)\s+(?:it|that)\s+"
        rf"(?:to\s+)?(?P<amount>{_QUANTITY})(?:\s*catnip)?[.!?]?",
        clean, _FLAGS)
    if not match:
        return None
    return _number(match["amount"], limit=MAX_CATNIP, label="Catnip amount")


def _target(text: str, *, requester_id: int, target_ids: Sequence[int],
            reply_target_id: int | None) -> int:
    ids = set(target_ids)
    if any(not _positive_id(value) for value in ids):
        raise ActionValidationError("The target evidence is invalid.", code="invalid_target")
    if text.lower() == "me":
        if ids or not _positive_id(requester_id):
            raise ActionValidationError("Please choose exactly one target member.",
                                        code="ambiguous_target")
        return requester_id
    if re.fullmatch(_MENTION, text, _FLAGS):
        uid = int(re.sub(r"[^0-9]", "", text))
        if len(ids) != 1 or uid not in ids:
            raise ActionValidationError("Please mention exactly one target member.",
                                        code="ambiguous_target")
        return uid
    if ids or not _positive_id(reply_target_id):
        raise ActionValidationError(
            "Reply to that member's message or mention the member explicitly.",
            code="ambiguous_target")
    return reply_target_id


def _normalize_action_word(text: str) -> str:
    """Normalize a small, explicit verb vocabulary; fuzzy-match only the first verb.

    Targets, role names, amounts, durations, and the rest of the sentence are
    never rewritten. A typo can select a parser branch, but cannot bypass typed
    validation or Discord-side authorization checks.
    """
    clean = _wake_text(text)
    if not clean:
        return clean

    # Multi-word aliases must be checked before reading the first token.
    for phrase, canonical in (
        (r"^take\s+away\b", "remove"),
        (r"^kick\s+out\b", "kick"),
        (r"^time\s+out\b", "timeout"),
    ):
        changed = re.sub(phrase, canonical, clean, count=1, flags=_FLAGS)
        if changed != clean:
            clean = changed
            break

    match = re.match(r"^([a-z]+)(?=\s|$)", clean, _FLAGS)
    if not match:
        return clean
    word = match.group(1).lower()
    aliases = {
        "give": "give", "assign": "assign", "timeout": "timeout",
        "unmute": "unmute", "untimeout": "untimeout", "remove": "remove",
        "take": "take", "kick": "kick", "ban": "ban", "add": "add",
        "mute": "mute",
        # Economy wording.
        "grant": "add", "award": "add", "credit": "add", "deposit": "add",
        "deduct": "remove", "subtract": "remove", "withdraw": "remove",
        # Moderation wording.
        "silence": "mute", "shush": "mute",
        "unsilence": "unmute", "expel": "kick", "banish": "ban",
        "undo": "undo", "reverse": "undo", "revert": "undo",
    }
    canonical = aliases.get(word)
    if canonical:
        return canonical + clean[match.end():]

    # Match against canonical verbs and their documented synonyms. Require a
    # clear margin over the runner-up so an uncertain word is never guessed.
    scored = sorted(
        ((SequenceMatcher(None, word, alias).ratio(), alias, target)
         for alias, target in aliases.items()),
        reverse=True,
    )
    if scored:
        best_score, _best_alias, best_target = scored[0]
        runner_up = scored[1][0] if len(scored) > 1 else 0.0
        if best_score >= 0.78 and best_score - runner_up >= 0.12:
            return best_target + clean[match.end():]
    return clean

def looks_like_action(text: str) -> bool:
    """Cheap deterministic prefilter so help/chat routing is not intercepted."""
    if type(text) is not str:
        return False
    clean = _normalize_action_word(text).strip()
    return bool(clean and _ACTION_LIKE.match(clean))


def _resolve_role_id(raw: str, *, role_ids: Sequence[int],
                     role_names: Mapping[str, int]) -> int:
    known_ids = {int(uid) for uid in role_names.values()}
    mention = re.fullmatch(r"<@&([0-9]{15,22})>", raw.strip())
    if mention:
        role_id = int(mention.group(1))
        if role_id not in set(role_ids) | known_ids:
            raise ActionValidationError("That role mention could not be verified in this server.",
                                        code="invalid_role")
        return role_id
    name = re.sub(r"\s+role$", "", raw.strip(), flags=_FLAGS).casefold()
    exact = [int(uid) for label, uid in role_names.items()
             if str(label).casefold() == name]
    if len(exact) == 1 and exact[0] in known_ids:
        return exact[0]
    # A typo may be corrected only when there is one clearly dominant role name.
    choices = [str(label).casefold() for label in role_names]
    close = get_close_matches(name, choices, n=2, cutoff=0.90)
    if close and (len(close) == 1 or
                  SequenceMatcher(None, name, close[0]).ratio()
                  - SequenceMatcher(None, name, close[1]).ratio() >= 0.10):
        uid = int(role_names[next(k for k in role_names if str(k).casefold() == close[0])])
        if uid in known_ids:
            return uid
    raise ActionValidationError("I couldn't identify one unambiguous server role. Mention the role or use its exact name.",
                                code="ambiguous_role")


def _parse_action_chain(clean: str, *, requester_id: int,
                        role_ids: Sequence[int],
                        role_names: Mapping[str, int] | None):
    """Parse a bounded chain of explicit, independently validated member actions."""
    parts = re.split(
        r"\s+and\s+(?=(?:add|give|award|grant|assign|mute|timeout|time\s+out|"
        r"unmute|untimeout|kick|ban|remove|take|deduct)\b)",
        clean, flags=_FLAGS)
    if len(parts) < 2:
        return None
    if len(parts) > 5:
        raise ActionValidationError(
            "Keep a chained request to five action clauses or fewer.",
            code="too_many_actions")
    allowed = {
        "economy.add_catnip", "economy.remove_catnip",
        "moderation.timeout", "moderation.remove_timeout",
        "moderation.kick", "moderation.ban", "roles.add",
    }
    combined = []
    for part in parts:
        clause_ids = [int(value) for value in
                      re.findall(r"<@!?([0-9]{15,22})>", part)]
        try:
            parsed = parse_action(
                part, requester_id=requester_id, target_ids=clause_ids,
                reply_target_id=None, role_ids=role_ids, role_names=role_names)
        except ActionValidationError:
            return None
        if isinstance(parsed, ActionProposal):
            clause_actions = (parsed,)
        elif isinstance(parsed, ActionBatch):
            clause_actions = parsed.actions
        else:
            return None
        if not clause_actions or any(item.action not in allowed for item in clause_actions):
            return None
        combined.extend(clause_actions)
        if len(combined) > 20:
            raise ActionValidationError(
                "A chained request can affect at most 20 member actions.",
                code="too_many_actions")
    return ActionBatch(tuple(combined), is_plan=True)


def parse_action(text: str, *, requester_id: int, target_ids: Sequence[int],
                 reply_target_id: int | None = None, role_ids: Sequence[int] = (),
                 role_names: Mapping[str, int] | None = None) -> ActionProposal | ActionBatch | None:
    """Parse a direct request into a closed, typed action; never authorize it."""
    if type(text) is not str:
        raise ActionValidationError("The request must be text.", code="invalid_request")
    raw = _wake_text(text)
    if "\n" in raw or "\r" in raw or len(raw) > 2000:
        raise ActionValidationError("Send one short action request on a single line.",
                                    code="invalid_request")
    clean = _normalize_action_word(text)
    clean = re.sub(r"\s+", " ", clean).strip()
    if re.match(r"^(?:remind\s+me\b|set\s+(?:a\s+)?reminder\b)", clean, _FLAGS):
        raise ActionValidationError("I haven't scheduled a reminder. Use /cinnamon-reminder create.",
                                    code="unsupported_action")
    chained = _parse_action_chain(
        clean, requester_id=requester_id, role_ids=role_ids,
        role_names=role_names)
    if chained is not None:
        return chained
    role_grant = re.fullmatch(
        rf"(?:add|give|grant|award)\s+(?:everyone|everybody|all(?:\s+members)?)\s+"
        rf"(?:in|with)\s+(?P<role><@&[0-9]{{15,22}}>|.+?)\s+(?:role\s+)?"
        rf"(?P<amount>{_QUANTITY})(?:\s*catnip)?[.!?]?", clean, _FLAGS)
    if not role_grant:
        role_grant = re.fullmatch(
            rf"(?:add|give|grant|award)\s+(?P<amount>{_QUANTITY})\s+to\s+"
            rf"(?:everyone|everybody|all(?:\s+members)?)\s+(?:in|with)\s+"
            rf"(?P<role><@&[0-9]{{15,22}}>|.+?)(?:\s+role)?[.!?]?",
            clean, _FLAGS)
    if role_grant:
        role_id = _resolve_role_id(role_grant["role"], role_ids=role_ids,
                                   role_names=role_names or {})
        amount = _number(role_grant["amount"], limit=MAX_CATNIP, label="Catnip amount")
        return validate_proposal(ActionProposal(
            "economy.add_catnip_role", requester_id, amount=amount,
            target_role_id=role_id))
    history = re.fullmatch(
        r"(?:show|view|check)\s+(?:(?:my|the)\s+)?(?:recent\s+)?"
        r"(?:action|actions)(?:\s+history)?|(?:show|view|check)\s+"
        r"(?:my\s+)?action\s+history", clean, _FLAGS)
    if history:
        return validate_proposal(ActionProposal("actions.history", requester_id))
    undo = re.fullmatch(
        r"undo\s+(?:(?:my|the)\s+)?(?:last|previous|most\s+recent)\s+action",
        clean, _FLAGS)
    if undo:
        return validate_proposal(ActionProposal("actions.undo_last", requester_id))
    cancel_game = re.fullmatch(
        r"cancel\s+(?:(?:the|my)\s+)?(?:current\s+)?hangry\s*games?(?:\s+game)?[.!?]?",
        clean, _FLAGS)
    if cancel_game:
        return validate_proposal(ActionProposal("hangry.cancel", requester_id))
    prize_set = re.fullmatch(
        rf"(?:set|change)\s+(?:the\s+)?(?:current\s+)?hangry\s*games?\s+"
        rf"(?:winner(?:'s)?\s+)?prize\s+(?:to|at)\s+(?P<prize>{_QUANTITY})"
        rf"(?:\s*catnip)?[.!?]?", clean, _FLAGS)
    if prize_set:
        prize = _number(prize_set["prize"], limit=200000, label="Hangry Games prize")
        return validate_proposal(ActionProposal("hangry.prize_set", requester_id, amount=prize))
    preview = re.fullmatch(
        r"(?:preview|check)\s+(?:(?:the\s+)?hangry\s*games?\s+)?"
        r"(?:with|from)\s+(?P<role><@&[0-9]{15,22}>|.+?)[.!?]?"
        r"|how\s+many\s+(?:people|members|players)\s+can\s+"
        r"(?:join|play)\s+(?:from|with)\s+(?P<role2><@&[0-9]{15,22}>|.+?)[.!?]?",
        clean, _FLAGS)
    if preview:
        role_id = _resolve_role_id(preview["role"] or preview["role2"],
                                   role_ids=role_ids, role_names=role_names or {})
        return validate_proposal(ActionProposal("hangry.role_preview", requester_id,
                                                target_role_id=role_id))
    scheduled = re.fullmatch(
        rf"(?:schedule|start)\s+(?:(?:a|the)\s+)?hangry\s*games?\s+with\s+"
        rf"(?P<role><@&[0-9]{{15,22}}>|.+?)\s+(?:in|after)\s+"
        rf"(?P<quantity>[0-9]+)\s*(?P<unit>{_UNIT})"
        rf"(?:\s+(?:and\s+)?give\s+(?:the\s+)?winner\s+"
        rf"(?P<prize>{_QUANTITY})(?:\s*catnip)?)?[.!?]?", clean, _FLAGS)
    if scheduled:
        role_id = _resolve_role_id(scheduled["role"], role_ids=role_ids,
                                   role_names=role_names or {})
        quantity = int(scheduled["quantity"])
        unit = scheduled["unit"].lower()
        delay = quantity * (1 if unit.startswith("s") else 60 if unit.startswith("m")
                            else 3600 if unit.startswith("h") else 86400)
        prize = (_number(scheduled["prize"], limit=200000, label="Hangry Games prize")
                 if scheduled["prize"] else 0)
        return validate_proposal(ActionProposal("hangry.role_schedule", requester_id,
                                                amount=prize, seconds=delay,
                                                target_role_id=role_id))
    game = re.fullmatch(
        rf"start\s+(?:(?:a|the)\s+)?hangry\s*games?\s+with\s+"
        rf"(?P<role><@&[0-9]{{15,22}}>|.+?)"
        rf"(?:\s+(?:and\s+)?give\s+(?:the\s+)?winner\s+"
        rf"(?P<prize>{_QUANTITY})(?:\s*catnip)?)?[.!?]?", clean, _FLAGS)
    if game:
        role_id = _resolve_role_id(game["role"], role_ids=role_ids,
                                   role_names=role_names or {})
        prize = (_number(game["prize"], limit=200000, label="Hangry Games prize")
                 if game["prize"] else 0)
        return validate_proposal(ActionProposal(
            "hangry.role_game", requester_id, amount=prize,
            target_role_id=role_id))
    if re.match(r"^start\s+(?:(?:a|the)\s+)?(?:hangry\s+games|game)\b", clean, _FLAGS):
        raise ActionValidationError("Specify a role: 'start Hangry Games with @role and give the winner 2k', or use /hangrygames new.",
                                    code="unsupported_action")
    action_probe = re.sub(r"[\r\n]+", " ", clean)
    if not clean or not _ACTION_LIKE.match(action_probe):
        return None
    if "\n" in clean or "\r" in clean or len(clean) > 2000:
        raise ActionValidationError("Send one short action request on a single line.",
                                    code="invalid_request")
    # One amount is granted independently to every explicitly mentioned member.
    multi = re.fullmatch(
        rf"(?:add|give)\s+(?P<amount>{_QUANTITY})\s*(?:catnip\s*)?to\s+"
        rf"(?P<targets>{_MENTION}(?:\s*(?:,|and)\s*{_MENTION})+)[.!?]?", clean, _FLAGS)
    if multi:
        ids = [int(x) for x in re.findall(r"<@!?([0-9]{15,22})>", multi["targets"])]
        all_ids = [int(x) for x in re.findall(r"<@!?([0-9]{15,22})>", clean)]
        if len(ids) < 2 or len(ids) > 20 or len(set(ids)) != len(ids) or set(all_ids) != set(target_ids):
            raise ActionValidationError("Every Catnip recipient must be a different, explicit member mention.",
                                        code="ambiguous_target")
        amount = _number(multi["amount"], limit=MAX_CATNIP, label="Catnip amount")
        return ActionBatch(tuple(validate_proposal(ActionProposal("economy.add_catnip", uid, amount=amount))
                                 for uid in ids))
    # One role can be assigned to a bounded list of explicitly mentioned members.
    multi_role = re.fullmatch(
        rf"(?:add|give|assign)\s+(?P<role><@&[0-9]{{15,22}}>|.+?\s+role)(?:\s+role)?\s+to\s+"
        rf"(?P<targets>{_MENTION}(?:\s*(?:,|and)\s*{_MENTION})+)[.!?]?", clean, _FLAGS)
    if multi_role:
        ids = [int(x) for x in re.findall(r"<@!?([0-9]{15,22})>", multi_role["targets"])]
        all_ids = [int(x) for x in re.findall(r"<@!?([0-9]{15,22})>", clean)]
        if (len(ids) > 20 or len(ids) != len(set(ids))
                or set(all_ids) != set(target_ids)):
            raise ActionValidationError("Mention up to 20 different members explicitly for a group role change.",
                                        code="ambiguous_target")
        role_id = _resolve_role_id(multi_role["role"], role_ids=role_ids,
                                   role_names=role_names or {})
        return ActionBatch(tuple(validate_proposal(ActionProposal(
            "roles.add", uid, target_role_id=role_id)) for uid in ids))
    # Role assignment: role names and role mentions are both supported.
    role_match = re.fullmatch(
        rf"(?:add|give|assign)\s+(?P<role><@&[0-9]{{15,22}}>|.+?\s+role)(?:\s+role)?\s+to\s+(?P<target>{_MENTION})[.!?]?",
        clean, _FLAGS)
    if role_match:
        uid = _target(role_match["target"], requester_id=requester_id,
                      target_ids=target_ids, reply_target_id=reply_target_id)
        role_id = _resolve_role_id(role_match["role"], role_ids=role_ids,
                                   role_names=role_names or {})
        return validate_proposal(ActionProposal("roles.add", uid, target_role_id=role_id))
    # Kick and ban always go through an explicit confirmation view.
    for verb, action in (("kick", "moderation.kick"), ("ban", "moderation.ban")):
        match = re.fullmatch(rf"{verb}\s+(?P<target>{_MENTION})[.!?]?", clean, _FLAGS)
        if match:
            uid = _target(match["target"], requester_id=requester_id,
                          target_ids=target_ids, reply_target_id=reply_target_id)
            return validate_proposal(ActionProposal(action, uid))
    # Existing combined currency + timeout syntax remains supported.
    batch = re.fullmatch(
        rf"add\s+(?P<amount>{_QUANTITY})\s+catnip\s+to\s+"
        rf"(?P<targets>{_MENTION}(?:\s*(?:,|and)\s*{_MENTION})*)"
        rf"\s*(?:,?\s+and\s+)?mute\s+(?P<mod>{_MENTION})"
        rf"\s+for\s+(?P<duration>{_QUANTITY})\s*(?P<unit>{_UNIT})[.!?]?",
        clean, _FLAGS)
    if batch:
        mentioned = [int(x) for x in re.findall(r"<@!?([0-9]{15,22})>", batch["targets"])]
        all_ids = [int(x) for x in re.findall(r"<@!?([0-9]{15,22})>", clean)]
        if len(mentioned) < 2 or len(mentioned) > 20 or len(set(mentioned)) != len(mentioned):
            raise ActionValidationError("List at least two different Catnip recipients.", code="ambiguous_target")
        if sorted(all_ids) != sorted(set(target_ids)) or len(all_ids) != len(set(all_ids)):
            raise ActionValidationError("Every target must be an explicit, unique member mention.", code="ambiguous_target")
        amount = _number(batch["amount"], limit=MAX_CATNIP, label="Catnip amount")
        quantity = _number(batch["duration"], limit=MAX_TIMEOUT_SECONDS, label="timeout duration")
        unit = batch["unit"].lower()
        seconds = quantity * (1 if unit.startswith("s") else 60 if unit.startswith("m")
                              else 3600 if unit.startswith("h") else 86400)
        actions = tuple(ActionProposal("economy.add_catnip", uid, amount=amount) for uid in mentioned)
        actions += (ActionProposal("moderation.timeout", int(batch["mod"].strip("<@!>")),
                                  seconds=seconds),)
        return ActionBatch(tuple(validate_proposal(x) for x in actions))
    for expression, action in (
        (_ADD, "economy.add_catnip"), (_GIVE, "economy.add_catnip"),
        (_REMOVE, "economy.remove_catnip"), (_TIMEOUT, "moderation.timeout"),
        (_UNTIMEOUT, "moderation.remove_timeout"),
    ):
        match = expression.fullmatch(clean)
        if not match:
            continue
        target = _target(match["target"], requester_id=requester_id,
                         target_ids=target_ids, reply_target_id=reply_target_id)
        amount, seconds = 0, 0
        if action.startswith("economy."):
            amount = _number(match["amount"], limit=MAX_CATNIP, label="Catnip amount")
        elif action == "moderation.timeout":
            quantity = _number(match["quantity"], limit=MAX_TIMEOUT_SECONDS,
                               label="timeout duration")
            unit = match["unit"].lower()
            seconds = quantity * (1 if unit.startswith("s") else 60 if unit.startswith("m")
                                  else 3600 if unit.startswith("h") else 86400)
        return validate_proposal(ActionProposal(action, target, amount, seconds))
    raise ActionValidationError(
        "I couldn't safely identify that action. Try 'add 2k to @member', "
        "'add yapper role to @member', 'mute @member for 1 minute', "
        "'kick @member', or 'ban @member'.",
        code="unsupported_request")
