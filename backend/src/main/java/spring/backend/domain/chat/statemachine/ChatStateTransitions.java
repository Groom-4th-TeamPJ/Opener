package spring.backend.domain.chat.statemachine;

import java.util.List;

// 전이 선언의 단일 소스
//
// Spring StateMachine 의 EnumStateMachineConfigurerAdapter 는 @SpringBootTest 없이 실행할 수 없어,
// 설정에 전이를 직접 적으면 전이 테이블을 단위 테스트할 방법이 없다.
// 순수 데이터로 분리해 설정과 테스트가 같은 값을 보게 한다
public final class ChatStateTransitions {

    private ChatStateTransitions() {
    }

    public static final List<ChatStateTransition> ALL = List.of(
            // 연결
            t(ChatSessionState.IDLE, ChatSessionEvent.CONNECT_SUCCESS, ChatSessionState.CONNECTED),

            // 정상 흐름
            t(ChatSessionState.CONNECTED, ChatSessionEvent.SEND_MESSAGE, ChatSessionState.PROCESSING),
            t(ChatSessionState.PROCESSING, ChatSessionEvent.STREAM_START, ChatSessionState.STREAMING),
            t(ChatSessionState.STREAMING, ChatSessionEvent.STREAM_COMPLETE, ChatSessionState.COMPLETED),

            // 오류 회수 - PROCESSING 에서의 STREAM_ERROR 는 첫 조각 전 실패(이력 읽기 실패 · 빈 응답 · 조립 실패)다
            t(ChatSessionState.PROCESSING, ChatSessionEvent.STREAM_ERROR, ChatSessionState.STREAM_ERROR),
            t(ChatSessionState.STREAMING, ChatSessionEvent.STREAM_ERROR, ChatSessionState.STREAM_ERROR),
            t(ChatSessionState.PROCESSING, ChatSessionEvent.STREAM_TIMEOUT, ChatSessionState.TIMEOUT),
            t(ChatSessionState.STREAMING, ChatSessionEvent.STREAM_TIMEOUT, ChatSessionState.TIMEOUT),

            // 재전송 - 같은 연결을 유지한 채 다음 질문을 받는다
            t(ChatSessionState.COMPLETED, ChatSessionEvent.SEND_MESSAGE, ChatSessionState.PROCESSING),
            t(ChatSessionState.STREAM_ERROR, ChatSessionEvent.SEND_MESSAGE, ChatSessionState.PROCESSING),
            t(ChatSessionState.TIMEOUT, ChatSessionEvent.SEND_MESSAGE, ChatSessionState.PROCESSING),

            // 강제 종료 - 연결이 끊긴 세션은 TERMINATED, 다음 질문은 받지 않는다
            t(ChatSessionState.CONNECTED, ChatSessionEvent.TERMINATE, ChatSessionState.TERMINATED),
            t(ChatSessionState.PROCESSING, ChatSessionEvent.TERMINATE, ChatSessionState.TERMINATED),
            t(ChatSessionState.STREAMING, ChatSessionEvent.TERMINATE, ChatSessionState.TERMINATED),
            t(ChatSessionState.COMPLETED, ChatSessionEvent.TERMINATE, ChatSessionState.TERMINATED),
            t(ChatSessionState.STREAM_ERROR, ChatSessionEvent.TERMINATE, ChatSessionState.TERMINATED),
            t(ChatSessionState.TIMEOUT, ChatSessionEvent.TERMINATE, ChatSessionState.TERMINATED),

            // 종료 - 어느 상태에서든 빠져나갈 수 있어야 세션이 갇히지 않는다
            t(ChatSessionState.CONNECTED, ChatSessionEvent.CLOSE, ChatSessionState.IDLE),
            t(ChatSessionState.COMPLETED, ChatSessionEvent.CLOSE, ChatSessionState.IDLE),
            t(ChatSessionState.PROCESSING, ChatSessionEvent.CLOSE, ChatSessionState.IDLE),
            t(ChatSessionState.STREAMING, ChatSessionEvent.CLOSE, ChatSessionState.IDLE),
            t(ChatSessionState.STREAM_ERROR, ChatSessionEvent.CLOSE, ChatSessionState.IDLE),
            t(ChatSessionState.TIMEOUT, ChatSessionEvent.CLOSE, ChatSessionState.IDLE),
            t(ChatSessionState.TERMINATED, ChatSessionEvent.CLOSE, ChatSessionState.IDLE)
    );

    // 이 (상태, 이벤트) 조합이 선언돼 있는가
    public static boolean allows(ChatSessionState source, ChatSessionEvent event) {
        return ALL.stream()
                .anyMatch(tr -> tr.source() == source && tr.event() == event);
    }

    private static ChatStateTransition t(
            ChatSessionState source, ChatSessionEvent event, ChatSessionState target) {
        return new ChatStateTransition(source, event, target);
    }
}
