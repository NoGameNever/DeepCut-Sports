# DeepCut Sports Buzzer Mode

Buzzer is a private lobby mode for exactly four players. The host picks the categories, difficulty, era and question count with the existing lobby settings. A standard match has 10 questions. The question bank must have enough approved questions for the selected filters.

## Rules

- Everyone gets five seconds to read each question and its choices. The first round also includes a three-second buffer for players entering from the lobby.
- Players have 15 seconds after reading to claim the buzz. The server awards the buzz to the first valid claim it accepts. The holder gets five seconds to answer, even if the claim came in just before the buzz window closed.
- A correct answer earns one point and ends the round. A wrong answer or timeout gives the player a strike and locks them out for the rest of that round. Other eligible players can buzz again if time remains.
- Players see the correct choice and the question-bank explanation, when available, for three seconds. The match ends after the last reveal. Highest score wins and tied players share their place.

| Strikes in the match | Buzzer delay on future questions |
| --- | ---: |
| 0 | 0 seconds |
| 1 | 1 second |
| 2 | 2 seconds |
| 3 | 4 seconds |
| 4 or more | 6 seconds |

Delay starts when the reading window ends. Strikes reset with a new match, including rematches. Buzzer points apply to match standings. Global leaderboard and Knowledge XP integration are outside this implementation.

## Implementation

FastAPI owns deadlines, buzz eligibility, strikes and scoring. MongoDB stores a versioned round state alongside the existing lobby. A conditional update gives one player the buzz and rejects stale actions by round and turn. The established match-question selector supplies the approved questions. The API gives each player the current prompt and choices and releases the answer at reveal. Legacy quiz and score submission endpoints reject Buzzer lobbies.

Authenticated WebSockets deliver state changes. The game uses authenticated HTTP for buzz and answer submissions, and polls for state if WebSockets are unavailable. Reconnecting players resume with their existing score and strikes. If a player who buzzed disconnects, their answer window expires on schedule. Directly competing buzzes can be affected by network latency.

## Review environment

Buzzer defaults to off. Set `BUZZER_MODE_ENABLED=true` on a separate review backend with its own database, and point the review Expo frontend at that backend. The lobby settings read the flag from the API. The server requires the flag for Buzzer settings and gameplay.

## Review checklist

1. Create a private lobby, select Buzzer, and confirm start is disabled with fewer than four members. For the first review match, use broad filters or select five questions.
2. Open four signed-in clients. Confirm each sees the same choices and that simultaneous buzzes have one winner.
3. Miss or time out and check that another player can buzz. Repeat on later questions and check each unlock delay.
4. Reload one client during a round. Verify it resumes with the current question and strikes. Finish a match, verify standings and ties, then start a rematch and confirm scores and strikes reset.
