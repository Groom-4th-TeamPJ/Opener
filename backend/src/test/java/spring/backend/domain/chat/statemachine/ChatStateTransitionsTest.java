package spring.backend.domain.chat.statemachine;

import java.util.EnumSet;
import java.util.Map;
import java.util.Set;
import java.util.stream.Collectors;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

// 전이 테이블은 이 서비스의 방어선인데 지금까지 목으로만 대체돼 한 번도 실행되지 않았다
class ChatStateTransitionsTest {

    @Test
    @DisplayName("스트리밍 중 재전송은 거부된다")
    void allows_스트리밍중_SEND_MESSAGE_거부된다() {
        // 허용하면 한 세션에 두 스트림이 겹쳐 청크가 뒤섞인다
        assertFalse(ChatStateTransitions.allows(
                ChatSessionState.STREAMING, ChatSessionEvent.SEND_MESSAGE));
    }

    @Test
    @DisplayName("연결 전 메시지 전송은 거부된다")
    void allows_IDLE에서_SEND_MESSAGE_거부된다() {
        // Sink 가 없으므로 응답을 보낼 곳이 없다
        assertFalse(ChatStateTransitions.allows(
                ChatSessionState.IDLE, ChatSessionEvent.SEND_MESSAGE));
    }

    @Test
    @DisplayName("에러 상태(STREAM_ERROR · TIMEOUT)에서는 같은 연결로 다음 질문을 받아 PROCESSING 으로 돌아온다")
    void allows_에러상태에서_SEND_MESSAGE_PROCESSING_복귀() {
        // 막으면 한 번 실패한 세션이 재연결 없이는 복구되지 않는다
        assertEquals(ChatSessionState.PROCESSING,
                target(ChatSessionState.STREAM_ERROR, ChatSessionEvent.SEND_MESSAGE));
        assertEquals(ChatSessionState.PROCESSING,
                target(ChatSessionState.TIMEOUT, ChatSessionEvent.SEND_MESSAGE));
    }

    @Test
    @DisplayName("TERMINATED 는 끝난 연결이라 다음 질문을 받지 않는다")
    void allows_TERMINATED에서_SEND_MESSAGE_거부된다() {
        assertFalse(ChatStateTransitions.allows(
                ChatSessionState.TERMINATED, ChatSessionEvent.SEND_MESSAGE));
    }

    @Test
    @DisplayName("빈 응답 회수 경로가 열려 있다")
    void allows_PROCESSING에서_STREAM_ERROR_허용된다() {
        // 청크가 하나도 안 온 채 실패하면 STREAMING 을 거치지 않는다
        // 이 전이가 없으면 세션이 PROCESSING 에 갇힌다
        assertTrue(ChatStateTransitions.allows(
                ChatSessionState.PROCESSING, ChatSessionEvent.STREAM_ERROR));
    }

    @Test
    @DisplayName("모든 상태에 도달하는 전이가 선언돼 있다")
    void ALL_모든상태가_전이대상에포함된다() {
        Set<ChatSessionState> reachable = ChatStateTransitions.ALL.stream()
                .map(ChatStateTransition::target)
                .collect(Collectors.toSet());
        reachable.add(ChatSessionState.IDLE); // 초기 상태

        // enum 에만 추가하고 전이를 안 만들면 도달 불가능한 상태가 생긴다
        assertTrue(reachable.containsAll(EnumSet.allOf(ChatSessionState.class)));
    }

    @Test
    @DisplayName("모든 상태에서 CLOSE 로 IDLE 로 빠져나갈 수 있다")
    void allows_모든상태에서_CLOSE_허용된다() {
        EnumSet.complementOf(EnumSet.of(ChatSessionState.IDLE))
                .forEach(state -> assertTrue(
                        ChatStateTransitions.allows(state, ChatSessionEvent.CLOSE),
                        state + " 에서 CLOSE 가 막혀 있다"));
    }

    @Test
    @DisplayName("세션 상태는 정확히 8개다 - 정상 5 · 에러 3")
    void 상태는_8개다() {
        assertEquals(
                Set.of("IDLE", "CONNECTED", "PROCESSING", "STREAMING", "COMPLETED",
                        "STREAM_ERROR", "TIMEOUT", "TERMINATED"),
                EnumSet.allOf(ChatSessionState.class).stream()
                        .map(Enum::name).collect(Collectors.toSet()));
    }

    // 선언된 (상태, 이벤트) → 도착 상태 전체를 시험이 따로 적는다 -> 표를 고치면 이 시험도 함께 고쳐야 한다
    private static final Map<String, ChatSessionState> DECLARED = Map.ofEntries(
            Map.entry("IDLE|CONNECT_SUCCESS", ChatSessionState.CONNECTED),
            Map.entry("CONNECTED|SEND_MESSAGE", ChatSessionState.PROCESSING),
            Map.entry("CONNECTED|CLOSE", ChatSessionState.IDLE),
            Map.entry("CONNECTED|TERMINATE", ChatSessionState.TERMINATED),
            Map.entry("PROCESSING|STREAM_START", ChatSessionState.STREAMING),
            Map.entry("PROCESSING|STREAM_ERROR", ChatSessionState.STREAM_ERROR),
            Map.entry("PROCESSING|STREAM_TIMEOUT", ChatSessionState.TIMEOUT),
            Map.entry("PROCESSING|CLOSE", ChatSessionState.IDLE),
            Map.entry("PROCESSING|TERMINATE", ChatSessionState.TERMINATED),
            Map.entry("STREAMING|STREAM_COMPLETE", ChatSessionState.COMPLETED),
            Map.entry("STREAMING|STREAM_ERROR", ChatSessionState.STREAM_ERROR),
            Map.entry("STREAMING|STREAM_TIMEOUT", ChatSessionState.TIMEOUT),
            Map.entry("STREAMING|CLOSE", ChatSessionState.IDLE),
            Map.entry("STREAMING|TERMINATE", ChatSessionState.TERMINATED),
            Map.entry("COMPLETED|SEND_MESSAGE", ChatSessionState.PROCESSING),
            Map.entry("COMPLETED|CLOSE", ChatSessionState.IDLE),
            Map.entry("COMPLETED|TERMINATE", ChatSessionState.TERMINATED),
            Map.entry("STREAM_ERROR|SEND_MESSAGE", ChatSessionState.PROCESSING),
            Map.entry("STREAM_ERROR|CLOSE", ChatSessionState.IDLE),
            Map.entry("STREAM_ERROR|TERMINATE", ChatSessionState.TERMINATED),
            Map.entry("TIMEOUT|SEND_MESSAGE", ChatSessionState.PROCESSING),
            Map.entry("TIMEOUT|CLOSE", ChatSessionState.IDLE),
            Map.entry("TIMEOUT|TERMINATE", ChatSessionState.TERMINATED),
            Map.entry("TERMINATED|CLOSE", ChatSessionState.IDLE));

    @Test
    @DisplayName("선언된 (상태, 이벤트) 쌍만 통과하고 나머지는 모두 거부된다")
    void 선언된쌍만_통과한다() {
        for (ChatSessionState state : ChatSessionState.values()) {
            for (ChatSessionEvent event : ChatSessionEvent.values()) {
                ChatSessionState expected = DECLARED.get(state + "|" + event);
                assertEquals(expected != null, ChatStateTransitions.allows(state, event),
                        state + " + " + event);
                if (expected != null) {
                    assertEquals(expected, target(state, event), state + " + " + event);
                }
            }
        }
        assertEquals(DECLARED.size(), ChatStateTransitions.ALL.size());
    }

    @Test
    @DisplayName("TIMEOUT 은 스트림 시간 초과 이벤트로, TERMINATED 는 연결 강제 종료 이벤트로 도달한다")
    void TIMEOUT_TERMINATED_도달경로가_있다() {
        assertEquals(ChatSessionState.TIMEOUT,
                target(ChatSessionState.PROCESSING, ChatSessionEvent.STREAM_TIMEOUT));
        assertEquals(ChatSessionState.TIMEOUT,
                target(ChatSessionState.STREAMING, ChatSessionEvent.STREAM_TIMEOUT));
        assertEquals(ChatSessionState.TERMINATED,
                target(ChatSessionState.STREAMING, ChatSessionEvent.TERMINATE));
    }

    private static ChatSessionState target(ChatSessionState source, ChatSessionEvent event) {
        return ChatStateTransitions.ALL.stream()
                .filter(tr -> tr.source() == source && tr.event() == event)
                .map(ChatStateTransition::target)
                .findFirst()
                .orElse(null);
    }
}
