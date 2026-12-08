package spring.backend.domain.chat.adapter;

// Replica · Master 읽기가 모두 실패해 이력을 알 수 없다 -> 빈 이력으로 바꾸지 않고 올려 보낸다
// BusinessException 이 아니다: llm-chat 서킷은 BusinessException 을 도메인 판정으로 보고 세지 않으므로, 이 예외여야 실패 호출로 집계된다
public class ChatHistoryUnavailableException extends RuntimeException {

    public ChatHistoryUnavailableException(String conversationId, Throwable cause) {
        super("대화 이력 읽기 실패 - conversationId: " + conversationId, cause);
    }
}
