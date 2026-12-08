package spring.backend.domain.chat.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.RETURNS_DEEP_STUBS;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.fasterxml.jackson.databind.ObjectMapper;
import io.github.resilience4j.circuitbreaker.CircuitBreaker;
import io.github.resilience4j.circuitbreaker.CircuitBreakerConfig;
import io.github.resilience4j.reactor.circuitbreaker.operator.CircuitBreakerOperator;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;
import java.util.List;
import java.util.UUID;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.messages.AssistantMessage;
import org.springframework.ai.chat.metadata.ChatGenerationMetadata;
import org.springframework.ai.chat.model.ChatResponse;
import org.springframework.ai.chat.model.Generation;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import org.springframework.data.redis.RedisConnectionFailureException;
import org.springframework.data.redis.core.ListOperations;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.statemachine.config.StateMachineFactory;
import org.springframework.transaction.PlatformTransactionManager;
import reactor.core.publisher.Flux;
import spring.backend.domain.can.service.spec.CanService;
import spring.backend.domain.chat.adapter.RedisChatHistoryAdapter;
import spring.backend.domain.chat.dto.request.ChatSendRequest;
import spring.backend.domain.chat.mapper.RedisMessageMapper;
import spring.backend.domain.chat.messaging.ChatMessageProducer;
import spring.backend.domain.chat.repository.spec.ChatMessageRepository;
import spring.backend.domain.chat.service.spec.ChatRedisService;
import spring.backend.domain.chat.service.spec.LlmService;
import spring.backend.domain.chat.service.spec.RagService;
import spring.backend.domain.chat.statemachine.ChatSessionEvent;
import spring.backend.domain.chat.statemachine.ChatSessionState;
import spring.backend.domain.chat.statemachine.ChatSessionStateMachineService;
import spring.backend.domain.chat.statemachine.ChatStateMachineConfig;
import spring.backend.domain.chat.util.PromptLoader;
import spring.backend.domain.exam.repository.jpa.JpaQuestionRepository;
import spring.backend.domain.exam.repository.spec.ExamResultRepository;
import spring.backend.domain.exam.repository.spec.QuestionResultRepository;
import spring.backend.domain.user.model.entity.User;
import spring.backend.domain.user.repository.spec.UserRepository;
import spring.backend.shared.response.exception.BusinessException;

// 이력 읽기가 Replica · Master 둘 다 실패하면 그 실패가 llm-chat 서킷에 실패 호출로 세어지고 세션이 PROCESSING 에 남지 않는다
// 전에는 어댑터가 모든 예외를 빈 이력으로 삼켜 서킷이 못 보았고, 질문은 이력 없이 답해졌다
// 한쪽이라도 읽히면(Replica 실패 → Master 성공 포함) 실패로 세지 않는다
class ChatHistoryFailureCircuitTest {

    private static final Long SESSION_ID = 42L;
    private static final UUID USER_ID = UUID.randomUUID();
    private static final String MESSAGE_KEY = "chat:{42}:messages";

    private StringRedisTemplate replica;
    private StringRedisTemplate master;
    private ListOperations<String, String> replicaList;
    private ListOperations<String, String> masterList;
    private ChatSessionStateMachineService stateMachine;
    private CircuitBreaker breaker;
    private ChatServiceImpl chatService;
    private ChatClient chatClient;
    private AnnotationConfigApplicationContext context;

    @BeforeEach
    @SuppressWarnings("unchecked")
    void setUp() {
        replica = mock(StringRedisTemplate.class);
        master = mock(StringRedisTemplate.class);
        replicaList = mock(ListOperations.class);
        masterList = mock(ListOperations.class);
        when(replica.opsForList()).thenReturn(replicaList);
        when(master.opsForList()).thenReturn(masterList);

        MeterRegistry meters = new SimpleMeterRegistry();
        ChatRedisServiceImpl redisService = new ChatRedisServiceImpl(new ObjectMapper(), replica, 20, meters, master);

        // 어댑터 → 플레인 LLM 서비스까지 실물, Claude 호출만 대역
        PromptLoader promptLoader = mock(PromptLoader.class);
        when(promptLoader.loadChatRulePrompt()).thenReturn("규칙");
        chatClient = mock(ChatClient.class, RETURNS_DEEP_STUBS);
        ChatClient.Builder builder = mock(ChatClient.Builder.class);
        when(builder.build()).thenReturn(chatClient);
        when(chatClient.prompt().system(anyString()).messages(any(List.class)).stream().chatResponse())
                .thenReturn(Flux.just(chunk("토큰", ""), chunk("", "end_turn")));
        PlainLlmService plain = new PlainLlmService(builder, new RedisChatHistoryAdapter(redisService), promptLoader);

        // yml 의 llm-chat 과 같은 정책(BusinessException 은 세지 않음) → 어스펙트가 하는 조립과 같다
        breaker = CircuitBreaker.of("llm-chat-test", CircuitBreakerConfig.custom()
                .slidingWindowSize(10)
                .minimumNumberOfCalls(5)
                .ignoreExceptions(BusinessException.class)
                .build());
        LlmService llm = mock(LlmService.class);
        when(llm.chatStream(anyString(), anyString(), anyLong())).thenAnswer(call ->
                plain.chatStream(call.getArgument(0), call.getArgument(1), call.getArgument(2))
                        .transformDeferred(CircuitBreakerOperator.of(breaker)));

        context = new AnnotationConfigApplicationContext(ChatStateMachineConfig.class);
        @SuppressWarnings("unchecked")
        StateMachineFactory<ChatSessionState, ChatSessionEvent> factory = context.getBean(StateMachineFactory.class);
        stateMachine = new ChatSessionStateMachineService(factory, meters);

        // 서비스가 쓰는 쪽은 대역 -> 질문 저장은 목록 길이 3 을 돌려줘 히스토리 범위가 [0, 1] 이 된다
        ChatRedisService writes = mock(ChatRedisService.class);
        when(writes.saveMessage(any(), any())).thenReturn(3L);
        chatService = newChatService(writes, llm, meters);
    }

    @AfterEach
    void tearDown() {
        context.close();
    }

    @Test
    @DisplayName("Replica 와 Master 읽기가 둘 다 실패하면 llm-chat 이 실패 호출 1건을 세고 세션은 PROCESSING 을 벗어나 에러 상태가 된다")
    void 둘다실패_서킷이실패로세고_세션은에러상태() throws Exception {
        when(replicaList.range(eq(MESSAGE_KEY), anyLong(), anyLong())).thenThrow(new RedisConnectionFailureException("replica down"));
        when(masterList.range(eq(MESSAGE_KEY), anyLong(), anyLong())).thenThrow(new RedisConnectionFailureException("master down"));

        ChatSessionState settled = sendQuestionAndAwaitSettled();

        assertEquals(1, breaker.getMetrics().getNumberOfFailedCalls());
        assertEquals(ChatSessionState.STREAM_ERROR, settled);
    }

    @Test
    @DisplayName("Replica 만 실패하고 Master 가 읽히면 실패로 세지 않고 답이 끝까지 간다")
    void 레플리카만실패_마스터성공_실패없음() throws Exception {
        when(replicaList.range(eq(MESSAGE_KEY), anyLong(), anyLong())).thenThrow(new RedisConnectionFailureException("replica down"));
        when(masterList.range(eq(MESSAGE_KEY), anyLong(), anyLong())).thenReturn(twoMessages());

        ChatSessionState settled = sendQuestionAndAwaitSettled();

        assertEquals(0, breaker.getMetrics().getNumberOfFailedCalls());
        assertEquals(ChatSessionState.COMPLETED, settled);
    }

    @Test
    @DisplayName("Replica 가 읽히면 Master 는 부르지 않고 실패로 세지 않는다")
    void 레플리카성공_실패없음() throws Exception {
        when(replicaList.range(eq(MESSAGE_KEY), anyLong(), anyLong())).thenReturn(twoMessages());

        ChatSessionState settled = sendQuestionAndAwaitSettled();

        assertEquals(0, breaker.getMetrics().getNumberOfFailedCalls());
        assertNotEquals(ChatSessionState.PROCESSING, settled);
        assertEquals(ChatSessionState.COMPLETED, settled);
    }

    @Test
    @DisplayName("토큰 간격 상한을 넘겨 스트림이 TimeoutException 으로 끝나면 세션은 TIMEOUT 상태가 된다")
    void 스트림시간초과_세션은TIMEOUT() throws Exception {
        when(replicaList.range(eq(MESSAGE_KEY), anyLong(), anyLong())).thenReturn(twoMessages());
        when(chatClient.prompt().system(anyString()).messages(any(List.class)).stream().chatResponse())
                .thenReturn(Flux.error(new java.util.concurrent.TimeoutException("token gap")));

        assertEquals(ChatSessionState.TIMEOUT, sendQuestionAndAwaitSettled());
    }

    // 질문 하나를 보내고 세션이 PROCESSING · STREAMING 을 벗어날 때까지 기다린다 (최대 5초)
    private ChatSessionState sendQuestionAndAwaitSettled() throws Exception {
        chatService.connectSession(SESSION_ID, USER_ID);
        chatService.processMessage(new ChatSendRequest(SESSION_ID, 1L, "현재 질문"), USER_ID);

        long deadline = System.nanoTime() + 5_000_000_000L;
        ChatSessionState state = stateMachine.getCurrentState(SESSION_ID);
        while ((state == ChatSessionState.PROCESSING || state == ChatSessionState.STREAMING)
                && System.nanoTime() < deadline) {
            Thread.sleep(20);
            state = stateMachine.getCurrentState(SESSION_ID);
        }
        return state;
    }

    private ChatServiceImpl newChatService(ChatRedisService writes, LlmService llm, MeterRegistry meters) {
        UserRepository userRepository = mock(UserRepository.class);
        User user = mock(User.class);
        when(userRepository.findUserById(USER_ID)).thenReturn(user);
        ExamResultRepository examResultRepository = mock(ExamResultRepository.class);
        when(examResultRepository.existsByIdAndUserId(SESSION_ID, USER_ID)).thenReturn(true);
        return new ChatServiceImpl(
                writes, llm, mock(RagService.class), new ObjectMapper(),
                userRepository, new RedisMessageMapper(), mock(ChatMessageRepository.class),
                mock(ChatMessageProducer.class), mock(StringRedisTemplate.class), mock(JpaQuestionRepository.class),
                mock(QuestionResultRepository.class), examResultRepository, mock(CanService.class),
                stateMachine, mock(PlatformTransactionManager.class), meters);
    }

    private static List<String> twoMessages() {
        return List.of(
                "{\"role\":\"USER\",\"message\":\"이전 질문\",\"timestamp\":null,\"partial\":false}",
                "{\"role\":\"LLM\",\"message\":\"이전 답\",\"timestamp\":null,\"partial\":false}");
    }

    private static ChatResponse chunk(String text, String finishReason) {
        return new ChatResponse(List.of(new Generation(new AssistantMessage(text),
                ChatGenerationMetadata.builder().finishReason(finishReason).build())));
    }
}
