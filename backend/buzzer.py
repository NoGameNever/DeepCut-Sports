"""Server-authoritative state for four-player Buzzer matches."""

import asyncio
import os
from copy import deepcopy
from time import time

from fastapi import Header, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

PLAYER_COUNT = 4
READ_SECONDS = 5
BUZZ_SECONDS = 15
ANSWER_SECONDS = 5
REVEAL_SECONDS = 3
STUN_SECONDS = (0, 1, 2, 4, 6)


def enabled() -> bool:
    return os.getenv("BUZZER_MODE_ENABLED", "").strip().lower() == "true"


class Buzz(BaseModel):
    round_index: int = Field(ge=0)
    turn: int = Field(ge=0)


class Answer(Buzz):
    option: int = Field(ge=0)


def _round(index, start):
    read_until = start + READ_SECONDS
    return dict(index=index, read_until=read_until, buzz_until=read_until + BUZZ_SECONDS,
                turn=0, owner=None, answer_until=None, locked=[], reveal_until=None)


def new_match(players, start):
    return {
        "version": 0, "round": _round(0, start), "complete": False,
        "players": {player["user_id"]: {"name": player["name"], "score": 0, "strikes": 0}
                    for player in players},
    }


def _unlock(match, player):
    strikes = match["players"][player]["strikes"]
    return match["round"]["read_until"] + STUN_SECONDS[min(strikes, len(STUN_SECONDS) - 1)]


def _reveal(round_, at):
    round_.update(owner=None, answer_until=None, reveal_until=at + REVEAL_SECONDS)


def _miss(match, at):
    round_ = match["round"]
    player = round_["owner"]
    match["players"][player]["strikes"] += 1
    round_["locked"].append(player)
    round_.update(owner=None, answer_until=None, turn=round_["turn"] + 1)
    if len(round_["locked"]) == PLAYER_COUNT or at >= round_["buzz_until"]:
        _reveal(round_, at)


def advance(match, total, now):
    """Advance due transitions using recorded deadlines, even after reconnect."""
    while not match["complete"]:
        round_ = match["round"]
        if round_["reveal_until"] is not None:
            if now < round_["reveal_until"]:
                break
            if round_["index"] + 1 == total:
                match["complete"] = True
            else:
                match["round"] = _round(round_["index"] + 1, round_["reveal_until"])
        elif round_["owner"] is not None:
            if now < round_["answer_until"]:
                break
            _miss(match, round_["answer_until"])
        elif now >= round_["buzz_until"]:
            _reveal(round_, round_["buzz_until"])
        else:
            break


def apply_action(match, questions, player, action, now):
    round_ = match["round"]
    if (match["complete"] or round_["reveal_until"] is not None
            or action.round_index != round_["index"] or action.turn != round_["turn"]):
        raise HTTPException(409, "This buzz or answer window has closed")
    if isinstance(action, Answer):
        if round_["owner"] != player:
            raise HTTPException(409, "Only the player who buzzed can answer")
        question = questions[round_["index"]]
        if action.option >= len(question["options"]):
            raise HTTPException(422, "Choose an available answer")
        if action.option == question["correct_index"]:
            match["players"][player]["score"] += 1
            _reveal(round_, now)
        else:
            _miss(match, now)
    else:
        if round_["owner"] is not None or player in round_["locked"] or now < _unlock(match, player):
            raise HTTPException(409, "Your buzzer is locked")
        round_.update(owner=player, answer_until=now + ANSWER_SECONDS)


def public_state(match, questions, player, now):
    round_ = match["round"]
    question = questions[round_["index"]]
    revealing = round_["reveal_until"] is not None
    if match["complete"]:
        phase = "complete"
    elif revealing:
        phase = "reveal"
    elif round_["owner"] is not None:
        phase = "answer"
    else:
        phase = "read" if now < round_["read_until"] else "buzz"
    return {
        "version": match["version"], "phase": phase, "round_index": round_["index"],
        "turn": round_["turn"], "total": len(questions), "server_now": now,
        "read_until": round_["read_until"], "buzz_until": round_["buzz_until"],
        "me": player, "unlock_at": _unlock(match, player),
        "locked_out": player in round_["locked"], "owner": round_["owner"],
        "answer_until": round_["answer_until"], "reveal_until": round_["reveal_until"],
        "players": [{"user_id": key, **value} for key, value in match["players"].items()],
        "question": {key: question[key] for key in ("question", "options")},
        "correct_index": question["correct_index"] if revealing else None,
        "explanation": question.get("explanation") if revealing else None,
    }


def register_routes(router, *, db, get_current_user, require_member):
    async def process(lobby_id, player, action=None):
        if not enabled():
            raise HTTPException(404, "Buzzer Mode is unavailable")
        for _ in range(12):
            lobby = await require_member(lobby_id, player)
            original = lobby.get("buzzer")
            if lobby["status"] not in ("active", "completed") or not original:
                raise HTTPException(409, "Buzzer match is unavailable")
            if player not in original["players"]:
                raise HTTPException(403, "You are not on the match roster")
            match = deepcopy(original)
            now = time()
            questions = lobby["questions"]
            advance(match, len(questions), now)
            error = None
            if action is not None:
                try:
                    apply_action(match, questions, player, action, now)
                except HTTPException as exc:
                    error = exc
            if match != original:
                match["version"] += 1
                changes = {"buzzer": match}
                if match["complete"]:
                    changes["status"] = "completed"
                result = await db.lobbies.update_one(
                    {"id": lobby_id, "status": lobby["status"], "buzzer.version": original["version"]},
                    {"$set": changes},
                )
                if not result.modified_count:
                    continue
            if error:
                raise error
            return public_state(match, questions, player, now)
        raise HTTPException(409, "Match state changed. Try again.")

    @router.get("/lobbies/{lobby_id}/buzzer")
    async def state(lobby_id: str, authorization: str = Header(None)):
        user = await get_current_user(authorization)
        return await process(lobby_id, user["user_id"])

    @router.post("/lobbies/{lobby_id}/buzzer/buzz")
    async def buzz(lobby_id: str, body: Buzz, authorization: str = Header(None)):
        user = await get_current_user(authorization)
        return await process(lobby_id, user["user_id"], body)

    @router.post("/lobbies/{lobby_id}/buzzer/answer")
    async def answer(lobby_id: str, body: Answer, authorization: str = Header(None)):
        user = await get_current_user(authorization)
        return await process(lobby_id, user["user_id"], body)

    @router.websocket("/lobbies/{lobby_id}/buzzer/live")
    async def live(socket: WebSocket, lobby_id: str):
        if not enabled():
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            token = await asyncio.wait_for(socket.receive_text(), timeout=5)
            authorization = f"Bearer {token}"
            user = await get_current_user(authorization)
            sent = None
            reauth_at = time() + 30
            while True:
                if time() >= reauth_at:
                    await get_current_user(authorization)
                    reauth_at = time() + 30
                current = await process(lobby_id, user["user_id"])
                key = (current["version"], current["phase"])
                if key != sent:
                    await socket.send_json(current)
                    sent = key
                if current["phase"] == "complete":
                    await socket.close()
                    return
                try:
                    message = await asyncio.wait_for(socket.receive(), timeout=0.25)
                except asyncio.TimeoutError:
                    continue
                if message["type"] == "websocket.disconnect":
                    return
                await socket.close(code=1008)
                return
        except (WebSocketDisconnect, KeyError):
            return
        except (HTTPException, asyncio.TimeoutError):
            await socket.close(code=1008)
