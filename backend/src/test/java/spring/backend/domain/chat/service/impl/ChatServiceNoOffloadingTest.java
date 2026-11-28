package spring.backend.domain.chat.service.impl;

import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;
import org.springframework.transaction.PlatformTransactionManager;
import reactor.core.Disposable;
import reactor.core.publisher.Flux;
import reactor.core.scheduler.Scheduler;
import reactor.core.scheduler.Schedulers;
import spring.backend.domain.can.service.spec.CanService;
import spring.backend.domain.chat.dto.request.ChatSendRequest;
import spring.backend.domain.chat.mapper.RedisMessageMapper;
import spring.backend.domain.chat.messaging.ChatMessageProducer;
import spring.backend.domain.chat.repository.spec.ChatMessageRepository;
import spring.backend.domain.chat.service.spec.ChatRedisService;
import spring.backend.domain.chat.service.spec.LlmService;
import spring.backend.domain.chat.service.spec.RagService;
import spring.backend.domain.chat.statemachine.ChatSessionEvent;
import spring.backend.domain.chat.statemachine.ChatSessionStateMachineService;
import spring.backend.domain.exam.repository.jpa.JpaQuestionRepository;
import spring.backend.domain.exam.repository.spec.ExamResultRepository;
import spring.backend.domain.exam.repository.spec.QuestionResultRepository;
import spring.backend.domain.user.model.entity.User;
import spring.backend.domain.user.repository.spec.UserRepository;

// r132 OF-1 - ChatServiceImplTest 의 오프로딩 효과 시험과 같은 장치·같은 BLOCK_MS·같은 시간 재기에서 오프로딩 단계만 빼고 B 세션 첫 청크 지연을 잰다
// 제품 코드는 그대로 두고 테스트 JVM 의 boundedElastic 공장을 공유 루프로 바꿔 publishOn 이 콜백을 받는 스레드를 응답 수신 스레드로 만든다 (시험 전용 배선)
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class ChatServiceNoOffloadingTest {

    private static final Long SESSION_ID = 1L;
    private static final UUID USER_ID = UUID.randomUUID();

    @Mock private ChatRedisService chatRedisService;
    @Mock private LlmService llmService;
    @Mock private RagService ragService;
    @Mock private UserRepository userRepository;
    @Mock private ChatMessageRepository chatMessageRepository;
    @Mock private ChatMessageProducer chatMessageProducer;
    @Mock private org.springframework.data.redis.core.StringRedisTemplate redisTemplate;
    @Mock private JpaQuestionRepository questionRepository;
    @Mock private QuestionResultRepository questionResultRepository;
    @Mock private ExamResultRepository examResultRepository;
    @Mock private CanService canService;
    @Mock private ChatSessionStateMachineService stateMachineService;
    @Mock private PlatformTransactionManager transactionManager;
    @Mock private User user;

    private ChatServiceImpl service;

    @BeforeEach
    void setUp() {
        service = new ChatServiceImpl(chatRedisService, llmService, ragService, new ObjectMapper(), userRepository, new RedisMessageMapper(),
                chatMessageRepository, chatMessageProducer, redisTemplate, questionRepository, questionResultRepository, examResultRepository,
                canService, stateMachineService, transactionManager, new SimpleMeterRegistry());
        when(userRepository.findUserById(USER_ID)).thenReturn(user);
        when(user.getName()).thenReturn("테스터");
        when(stateMachineService.sendEvent(SESSION_ID, ChatSessionEvent.SEND_MESSAGE)).thenReturn(true);
        when(examResultRepository.existsByIdAndUserId(SESSION_ID, USER_ID)).thenReturn(true);
    }

    @Test
    @DisplayName("오프로딩 단계가 없으면 한 세션의 콜백 블로킹이 같은 루프를 쓰는 다른 세션의 첫 청크를 블로킹만큼 밀어낸다")
    void processMessage_오프로딩이_없으면_한세션의_블로킹이_다른세션을_밀어낸다() throws Exception {
        final long BLOCK_MS = 300;                 // 기존 시험과 같은 값 - A 콜백 안의 Redis 저장 · 상태 전이를 대신하는 지연
        final Long OTHER = 2L;
        Scheduler sharedLoop = Schedulers.newSingle("shared-loop");   // 두 세션이 한 루프를 공유
        CountDownLatch bServed = new CountDownLatch(1);
        AtomicLong bServedAt = new AtomicLong();
        long startedAt;

        // publishOn(Schedulers.boundedElastic()) 이 쓰는 공장을 공유 루프로 바꾼다 - 콜백이 응답 수신 스레드에서 그대로 돈다 (끝나면 finally 에서 되돌림)
        Schedulers.setFactory(new Schedulers.Factory() {
            @Override
            public Scheduler newBoundedElastic(int threadCap, int queuedTaskCap, java.util.concurrent.ThreadFactory threadFactory, int ttlSeconds) {
                return sharedLoop;
            }
        });
        try {
            when(llmService.chatStream(eq(SESSION_ID.toString()), eq("질문"), anyLong()))
                    .thenReturn(Flux.just("A").subscribeOn(sharedLoop));
            when(llmService.chatStream(eq(OTHER.toString()), eq("질문"), anyLong()))
                    .thenReturn(Flux.just("B").subscribeOn(sharedLoop));

            when(stateMachineService.sendEvent(OTHER, ChatSessionEvent.SEND_MESSAGE)).thenReturn(true);
            when(examResultRepository.existsByIdAndUserId(OTHER, USER_ID)).thenReturn(true);
            when(stateMachineService.sendEvent(SESSION_ID, ChatSessionEvent.STREAM_START))
                    .thenAnswer(inv -> { Thread.sleep(BLOCK_MS); return true; });
            when(stateMachineService.sendEvent(OTHER, ChatSessionEvent.STREAM_START))
                    .thenAnswer(inv -> { bServedAt.set(System.nanoTime()); bServed.countDown(); return true; });

            Disposable sseA = service.connectSession(SESSION_ID, USER_ID).subscribe();
            Disposable sseB = service.connectSession(OTHER, USER_ID).subscribe();

            startedAt = System.nanoTime();
            service.processMessage(new ChatSendRequest(SESSION_ID, 10L, "질문"), USER_ID);
            service.processMessage(new ChatSendRequest(OTHER, 10L, "질문"), USER_ID);

            assertTrue(bServed.await(5, TimeUnit.SECONDS), "B 세션 콜백이 실행되지 않음");
            sseA.dispose();
            sseB.dispose();
        } finally {
            Schedulers.resetFactory();
            sharedLoop.dispose();
        }

        long delayMs = (bServedAt.get() - startedAt) / 1_000_000;
        System.out.println("[오프로딩 없음] A 콜백 블로킹 " + BLOCK_MS + "ms · B 세션 첫 청크까지 " + delayMs + "ms");

        assertTrue(delayMs >= BLOCK_MS * 4 / 5,
                "B 가 A 의 블로킹만큼 밀리지 않았다 - 오프로딩이 꺼지지 않음: " + delayMs + "ms");
    }
}
