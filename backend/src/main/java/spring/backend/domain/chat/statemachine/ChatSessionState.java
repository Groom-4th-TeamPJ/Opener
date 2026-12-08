package spring.backend.domain.chat.statemachine;

// 채팅 세션의 가능한 상태를 enum 으로 고정 -> 문자열/boolean 플래그 난립 막고 잘못된 전이를 컴파일 단위로 차단
public enum ChatSessionState {
    IDLE,        // 초기 상태 (연결 전)
    CONNECTED,   // SSE 연결 완료, 메시지 대기 중
    PROCESSING,  // LLM/RAG 요청 전송됨, 응답 대기 중
    STREAMING,   // 스트리밍 청크 수신 중
    COMPLETED,   // 스트리밍 완료, 새 메시지 대기 중
    // 에러 3개 -> STREAM_ERROR · TIMEOUT 은 같은 연결로 다음 질문을 받아 PROCESSING 으로 돌아오고, TERMINATED 는 끝난 연결이다
    STREAM_ERROR,   // 스트리밍 중이거나 첫 조각 전에 오류가 난 턴 (이력 읽기 실패 포함)
    TIMEOUT,        // 토큰 사이 간격 상한을 넘겨 끊긴 턴
    TERMINATED      // 클라이언트 취소 · 버퍼 초과 · 죽은 연결로 강제로 끝난 연결
}
