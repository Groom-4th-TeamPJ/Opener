package spring.backend.domain.chat.statemachine;

// 상태를 바꾸는 트리거를 enum 으로 분리 -> 상태 전이 규칙을 이벤트 기준으로 한 곳에서 선언 가능
public enum ChatSessionEvent {
    CONNECT_SUCCESS,   // SSE 연결 성공
    SEND_MESSAGE,      // 사용자 메시지 전송 (LLM/RAG 호출 시작)
    STREAM_START,      // 첫 번째 청크 수신
    STREAM_COMPLETE,   // 스트리밍 완료
    STREAM_ERROR,      // 스트리밍 중 오류 발생
    STREAM_TIMEOUT,    // 토큰 사이 간격 상한 초과
    TERMINATE,         // 연결 강제 종료 (클라이언트 취소 · 버퍼 초과 · 죽은 연결)
    CLOSE              // 세션 정상 종료 (명시적 disconnect)
}
