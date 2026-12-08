package spring.backend.domain.chat.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.github.resilience4j.circuitbreaker.CallNotPermittedException;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.test.util.ReflectionTestUtils;
import spring.backend.shared.response.codes.ErrorCode;
import spring.backend.shared.response.exception.BusinessException;

import static org.mockito.Mockito.mock;

// 인가 단계(소유자 검증 · 세션 선점)는 닫음(fail-close)이다 -> 서킷 OPEN 은 503(C_011), OPEN 전 Redis 오류는 500(C_002)
// 같은 503 으로 답하면 클라이언트가 "잠시 뒤 재시도" 와 "서버 오류" 를 구분하지 못한다
class SessionOwnerErrorCodeTest {

    private static final Long SESSION_ID = 42L;
    private static final UUID USER_ID = UUID.randomUUID();

    private ChatRedisServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new ChatRedisServiceImpl(new ObjectMapper(), mock(StringRedisTemplate.class), 20,
                new SimpleMeterRegistry(), mock(StringRedisTemplate.class));
    }

    @Test
    @DisplayName("redis-chat 이 OPEN 이면 소유자 검증은 503 C_011 로 닫힌다")
    void validateSessionOwner_서킷OPEN_503_C011() {
        BusinessException ex = assertThrows(BusinessException.class, () -> invoke("validateSessionOwnerFallback", openCircuit()));

        assertCode(ex, 503, "C_011");
    }

    @Test
    @DisplayName("OPEN 전 Redis 오류(서킷 CLOSED)는 소유자 검증에서 500 C_002 로 닫힌다")
    void validateSessionOwner_레디스오류_500_C002() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> invoke("validateSessionOwnerFallback", new RedisConnectionFailureException("node down")));

        assertCode(ex, 500, "C_002");
    }

    @Test
    @DisplayName("redis-chat 이 OPEN 이면 세션 선점도 503 C_011 로 닫힌다")
    void initializeSession_서킷OPEN_503_C011() {
        BusinessException ex = assertThrows(BusinessException.class, () -> invoke("initializeSessionFallback", openCircuit()));

        assertCode(ex, 503, "C_011");
    }

    @Test
    @DisplayName("OPEN 전 Redis 오류는 세션 선점에서 500 C_002 로 닫힌다")
    void initializeSession_레디스오류_500_C002() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> invoke("initializeSessionFallback", new RedisConnectionFailureException("node down")));

        assertCode(ex, 500, "C_002");
    }

    @Test
    @DisplayName("소유자 불일치 같은 도메인 거절은 코드가 바뀌지 않고 그대로 던져진다")
    void validateSessionOwner_도메인예외_그대로() {
        BusinessException denied = new BusinessException(ErrorCode.SESSION_ACCESS_DENIED);

        BusinessException ex = assertThrows(BusinessException.class, () -> invoke("validateSessionOwnerFallback", denied));

        assertCode(ex, 403, "C_013");
    }

    private void invoke(String fallback, Throwable cause) {
        ReflectionTestUtils.invokeMethod(service, fallback, SESSION_ID, USER_ID, cause);
    }

    private CallNotPermittedException openCircuit() {
        CircuitBreaker open = CircuitBreaker.ofDefaults("redis-chat-test");
        open.transitionToOpenState();
        return CallNotPermittedException.createCallNotPermittedException(open);
    }

    private void assertCode(BusinessException ex, int status, String code) {
        assertEquals(status, ex.getErrorCode().getStatus());
        assertEquals(code, ex.getErrorCode().getCode());
    }
}
