from pathlib import Path
import sys

from fastapi import HTTPException
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import buzzer


QUESTIONS = [{"question": "Which team won?", "options": ["A", "B"],
              "correct_index": 0, "explanation": "A won the final."}] * 2


@pytest.fixture
def match():
    return buzzer.new_match([{"user_id": str(i), "name": f"Player {i}"} for i in range(4)], 100)


def test_first_buzz_claims_and_reveal_hides_answer_until_scored(match):
    action = buzzer.Buzz(round_index=0, turn=0)
    with pytest.raises(HTTPException):
        buzzer.apply_action(match, QUESTIONS, "0", action, 104)
    buzzer.apply_action(match, QUESTIONS, "0", action, 105)
    with pytest.raises(HTTPException):
        buzzer.apply_action(match, QUESTIONS, "1", action, 105)
    assert buzzer.public_state(match, QUESTIONS, "1", 105)["correct_index"] is None
    answer = buzzer.Answer(round_index=0, turn=0, option=0)
    with pytest.raises(HTTPException):
        buzzer.apply_action(match, QUESTIONS, "1", answer, 106)
    buzzer.apply_action(match, QUESTIONS, "0", answer, 106)
    view = buzzer.public_state(match, QUESTIONS, "1", 106)
    assert view["correct_index"] == 0 and view["explanation"] == "A won the final."
    assert match["players"]["0"]["score"] == 1


def test_wrong_answer_and_timeout_reopen_buzz_and_stun_next_round(match):
    buzzer.apply_action(match, QUESTIONS, "0", buzzer.Buzz(round_index=0, turn=0), 105)
    buzzer.apply_action(match, QUESTIONS, "0", buzzer.Answer(round_index=0, turn=0, option=1), 106)
    assert match["players"]["0"]["strikes"] == 1
    assert buzzer.public_state(match, QUESTIONS, "0", 106)["locked_out"]
    with pytest.raises(HTTPException):
        buzzer.apply_action(match, QUESTIONS, "1", buzzer.Buzz(round_index=0, turn=0), 106)
    buzzer.apply_action(match, QUESTIONS, "1", buzzer.Buzz(round_index=0, turn=1), 107)
    buzzer.advance(match, 2, 112)
    assert match["players"]["1"]["strikes"] == 1
    buzzer.apply_action(match, QUESTIONS, "2", buzzer.Buzz(round_index=0, turn=2), 113)
    buzzer.apply_action(match, QUESTIONS, "2", buzzer.Answer(round_index=0, turn=2, option=0), 114)
    buzzer.advance(match, 2, 122)
    view = buzzer.public_state(match, QUESTIONS, "0", 122)
    assert view["unlock_at"] == 123 and view["locked_out"] is False
    with pytest.raises(HTTPException):
        buzzer.apply_action(match, QUESTIONS, "0", buzzer.Buzz(round_index=1, turn=0), 122)
    buzzer.apply_action(match, QUESTIONS, "0", buzzer.Buzz(round_index=1, turn=0), 123)


@pytest.mark.parametrize(("strikes", "delay"), [(0, 0), (1, 1), (2, 2), (3, 4), (4, 6), (9, 6)])
def test_stun_progression(match, strikes, delay):
    match["players"]["0"]["strikes"] = strikes
    assert buzzer.public_state(match, QUESTIONS, "0", 105)["unlock_at"] == 105 + delay


def test_idle_match_advances_to_completed_standings(match):
    buzzer.advance(match, len(QUESTIONS), 146)
    view = buzzer.public_state(match, QUESTIONS, "0", 146)
    assert view["phase"] == "complete" and view["round_index"] == 1
    assert all(player["score"] == player["strikes"] == 0 for player in view["players"])
