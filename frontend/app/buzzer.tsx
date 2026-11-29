import { useCallback, useEffect, useRef, useState } from "react";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useSafeAreaInsets } from "react-native-safe-area-context";

import { api, BuzzerState, openBuzzerSocket } from "@/src/api/client";
import { StickerButton } from "@/src/components/StickerControls";
import { colors, fonts, radius, spacing } from "@/src/theme/theme";

export default function BuzzerScreen() {
  const { lobbyId } = useLocalSearchParams<{ lobbyId: string }>();
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const [state, setState] = useState<BuzzerState>();
  const [now, setNow] = useState(Date.now() / 1000);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const last = useRef<BuzzerState | undefined>(undefined);
  const receivedAt = useRef(now);

  const receive = useCallback((next: BuzzerState) => {
    const previous = last.current;
    if (previous && (next.version < previous.version || next.server_now < previous.server_now)) return;
    last.current = next;
    receivedAt.current = Date.now() / 1000;
    setState(next);
    setNow(receivedAt.current);
  }, []);

  useEffect(() => {
    if (!lobbyId) return;
    let stopped = false;
    let socket: WebSocket | undefined;
    let live = false;
    let loading = false;
    let retry: ReturnType<typeof setTimeout> | undefined;

    const refresh = async () => {
      if (stopped || live || loading || last.current?.phase === "complete") return;
      loading = true;
      try {
        const result = await api.buzzerState(lobbyId);
        if (!stopped) {
          receive(result);
          setError("");
        }
      } catch (e: any) {
        if (!stopped) setError(e.detail || "Reconnecting to the match…");
      } finally {
        loading = false;
      }
    };

    const connect = async () => {
      if (stopped || last.current?.phase === "complete") return;
      try {
        const connection = await openBuzzerSocket(lobbyId);
        if (stopped) {
          connection.close();
          return;
        }
        socket = connection;
        connection.onmessage = (event) => {
          if (!stopped) {
            live = true;
            receive(JSON.parse(event.data) as BuzzerState);
            setError("");
          }
        };
        connection.onerror = () => connection.close();
        connection.onclose = () => {
          live = false;
          if (!stopped && last.current?.phase !== "complete") {
            void refresh();
            retry = setTimeout(connect, 1500);
          }
        };
      } catch {
        if (!stopped) retry = setTimeout(connect, 1500);
      }
    };
    void refresh();
    void connect();
    const poll = setInterval(refresh, 1000);
    const ticker = setInterval(() => setNow(Date.now() / 1000), 100);
    return () => {
      stopped = true;
      clearInterval(poll);
      clearInterval(ticker);
      if (retry) clearTimeout(retry);
      socket?.close();
    };
  }, [lobbyId, receive]);

  const back = () => {
    if (lobbyId && state?.phase === "complete") router.replace(`/lobby/${lobbyId}`);
    else router.replace("/(tabs)");
  };

  const act = async (option?: number) => {
    if (!lobbyId || !state || pending.current) return;
    pending.current = true;
    setBusy(true);
    setError("");
    const turn = { round_index: state.round_index, turn: state.turn };
    try {
      receive(option === undefined
        ? await api.buzz(lobbyId, turn)
        : await api.buzzerAnswer(lobbyId, { ...turn, option }));
    } catch (e: any) {
      setError(e.detail || "Couldn’t send your answer or buzz. Try again.");
      try { receive(await api.buzzerState(lobbyId)); } catch {}
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };

  const serverNow = state ? state.server_now + Math.max(0, now - receivedAt.current) : 0;
  const seconds = (deadline: number | null) => Math.max(0, Math.ceil((deadline ?? serverNow) - serverNow));
  const phase = state?.phase;
  const reading = phase === "read" && seconds(state?.read_until ?? null) > 0;
  const canBuzz = state && (phase === "buzz" || (phase === "read" && !reading))
    && !state.locked_out && seconds(state.unlock_at) === 0 && seconds(state.buzz_until) > 0;
  const canAnswer = state && phase === "answer" && state.owner === state.me && seconds(state.answer_until) > 0;
  const owner = state?.players.find((player) => player.user_id === state.owner);
  const ranked = [...(state?.players ?? [])].sort((a, b) => b.score - a.score);
  const winners = ranked.filter((player) => player.score === ranked[0]?.score);
  let status = "Joining the match…";
  if (state) {
    if (phase === "complete") status = winners.length === 1
      ? `${winners[0].name} wins!`
      : `Tie · ${winners.map((player) => player.name).join(", ")}`;
    else if (phase === "reveal") status = `Answer reveal · ${seconds(state.reveal_until)}s`;
    else if (phase === "answer") status = `${state.owner === state.me ? "Your answer" : `${owner?.name ?? "A player"} is answering`} · ${seconds(state.answer_until)}s`;
    else if (reading) status = `Read the question · ${seconds(state.read_until)}s`;
    else if (state.locked_out) status = "You’re out for this question";
    else if (seconds(state.unlock_at) > 0) status = `Buzzer unlocks in ${seconds(state.unlock_at)}s`;
    else status = `Buzz in · ${seconds(state.buzz_until)}s left`;
  }

  return (
    <ScrollView style={styles.screen} contentContainerStyle={[styles.content, { paddingTop: insets.top + spacing.md, paddingBottom: insets.bottom + spacing.lg }]}>
      <Text style={styles.title}>Buzzer</Text>
      <Text style={styles.status}>{status}</Text>
      {state && phase !== "complete" && (
        <>
          <Text style={styles.detail}>Question {state.round_index + 1} of {state.total}</Text>
          <Text style={styles.question}>{state.question.question}</Text>
          {state.question.options.map((option, index) => (
            canAnswer
              ? <StickerButton key={index} label={option} tone="cyan" fullWidth loading={busy} onPress={() => void act(index)} />
              : <Text key={index} style={[styles.option, state.correct_index === index && styles.correct]}>{option}</Text>
          ))}
          {state.explanation && <Text style={styles.detail}>{state.explanation}</Text>}
          {(phase === "read" || phase === "buzz") && (
            <StickerButton label="Buzz in" icon="flash" tone="brand" fullWidth loading={busy} disabled={!canBuzz} onPress={() => void act()} />
          )}
        </>
      )}
      {ranked.map((player) => (
        <View key={player.user_id} style={styles.player}>
          <Text style={styles.detail}>{player.name}{player.user_id === state?.me ? " (you)" : ""}</Text>
          <Text style={styles.detail}>{player.score} pts · {player.strikes} strikes</Text>
        </View>
      ))}
      {!!error && <Text accessibilityRole="alert" style={styles.error}>{error}</Text>}
      <StickerButton label={phase === "complete" ? "Back to lobby" : "Exit to home"} tone="cyan" onPress={back} />
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.surface },
  content: { width: "100%", maxWidth: 680, alignSelf: "center", paddingHorizontal: spacing.lg, gap: spacing.md },
  title: { color: colors.brandPrimary, fontFamily: fonts.poster, fontSize: 36 },
  status: { color: colors.onSurface, fontFamily: fonts.bodySemiBold, fontSize: 20 },
  question: { color: colors.onSurface, fontFamily: fonts.bodySemiBold, fontSize: 24 },
  option: { color: colors.onSurface, backgroundColor: colors.surfaceSecondary, borderRadius: radius.md, padding: spacing.md },
  correct: { color: colors.ink, backgroundColor: colors.gold },
  player: { flexDirection: "row", justifyContent: "space-between", gap: spacing.md },
  detail: { color: colors.onSurfaceSecondary, fontFamily: fonts.body, fontSize: 16 },
  error: { color: colors.error, fontFamily: fonts.body, fontSize: 16 },
});
