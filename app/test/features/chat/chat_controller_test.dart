import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:upb_assistant/features/chat/data/chat_api_client.dart';
import 'package:upb_assistant/features/chat/data/chat_models.dart';
import 'package:upb_assistant/features/chat/presentation/chat_controller.dart';
import 'package:upb_assistant/features/chat/presentation/chat_state.dart';

class _FakeChatApiClient implements ChatApiClient {
  _FakeChatApiClient(this._streamBuilder);

  final Stream<ChatStreamEvent> Function(String question) _streamBuilder;
  final List<String> sentQuestions = [];

  @override
  String get baseUrl => 'http://test';

  @override
  Future<bool> checkHealth() async => true;

  @override
  Future<ChatResponse> sendMessage(String question) {
    throw UnimplementedError();
  }

  @override
  Stream<ChatStreamEvent> streamMessage(String question) {
    sentQuestions.add(question);
    return _streamBuilder(question);
  }

  @override
  void close() {}
}

void main() {
  test('sendMessage ignores blank input', () async {
    final fakeClient = _FakeChatApiClient((_) => const Stream.empty());
    final container = ProviderContainer(
      overrides: [chatApiClientProvider.overrideWithValue(fakeClient)],
    );
    addTearDown(container.dispose);

    await container.read(chatControllerProvider.notifier).sendMessage('   ');

    final state = container.read(chatControllerProvider);
    expect(fakeClient.sentQuestions, isEmpty);
    expect(state.messages, isEmpty);
    expect(state.isSending, isFalse);
  });

  test(
    'sendMessage streams citations and text deltas into assistant message',
    () async {
      const citation = Citation(
        index: 1,
        title: 'MFA Guide',
        url: 'https://wiki.unipb.pt/en/ccom/public/MFA',
        sourceType: 'html',
      );
      final fakeClient = _FakeChatApiClient(
        (_) => Stream<ChatStreamEvent>.fromIterable(const [
          CitationsEvent([citation]),
          DeltaEvent('Activate MFA '),
          DeltaEvent('in the UPB portal [1].'),
          DoneEvent(),
        ]),
      );
      final container = ProviderContainer(
        overrides: [chatApiClientProvider.overrideWithValue(fakeClient)],
      );
      addTearDown(container.dispose);

      await container
          .read(chatControllerProvider.notifier)
          .sendMessage('  How do I enable MFA?  ');

      final state = container.read(chatControllerProvider);
      expect(fakeClient.sentQuestions, ['How do I enable MFA?']);
      expect(state.isSending, isFalse);
      expect(state.errorMessage, isNull);
      expect(state.messages, hasLength(2));

      expect(state.messages[0].role, MessageRole.user);
      expect(state.messages[0].text, 'How do I enable MFA?');

      expect(state.messages[1].role, MessageRole.assistant);
      expect(state.messages[1].text, 'Activate MFA in the UPB portal [1].');
      expect(state.messages[1].citations, hasLength(1));
      expect(state.messages[1].citations.first.title, 'MFA Guide');
      expect(state.messages[1].isStreaming, isFalse);
    },
  );

  test('sendMessage drops empty placeholder and formats 429 error', () async {
    final fakeClient = _FakeChatApiClient(
      (_) => Stream<ChatStreamEvent>.error(
        const ChatApiException(
          'Rate limit exceeded.',
          statusCode: 429,
          retryAfterSeconds: 30,
        ),
      ),
    );
    final container = ProviderContainer(
      overrides: [chatApiClientProvider.overrideWithValue(fakeClient)],
    );
    addTearDown(container.dispose);

    await container.read(chatControllerProvider.notifier).sendMessage('Hello');

    final state = container.read(chatControllerProvider);
    expect(state.isSending, isFalse);
    expect(state.messages, hasLength(1));
    expect(state.messages.first.role, MessageRole.user);
    expect(state.errorMessage, 'Rate limit exceeded. Try again in 30s.');
  });

  test(
    'sendMessage keeps partial text when mid-stream ErrorEvent arrives',
    () async {
      final fakeClient = _FakeChatApiClient(
        (_) => Stream<ChatStreamEvent>.fromIterable(const [
          DeltaEvent('Partial answer...'),
          ErrorEvent('Stream interrupted.'),
        ]),
      );
      final container = ProviderContainer(
        overrides: [chatApiClientProvider.overrideWithValue(fakeClient)],
      );
      addTearDown(container.dispose);

      await container
          .read(chatControllerProvider.notifier)
          .sendMessage('Library?');

      final state = container.read(chatControllerProvider);
      expect(state.isSending, isFalse);
      expect(state.messages, hasLength(2));
      expect(state.messages[1].text, 'Partial answer...');
      expect(state.messages[1].isStreaming, isFalse);
      expect(state.errorMessage, 'Stream interrupted.');
    },
  );

  test('clearError and clearChat reset error and conversation', () async {
    final fakeClient = _FakeChatApiClient(
      (_) => Stream<ChatStreamEvent>.fromIterable(const [
        DeltaEvent('Answer'),
        ErrorEvent('Temporary error'),
      ]),
    );
    final container = ProviderContainer(
      overrides: [chatApiClientProvider.overrideWithValue(fakeClient)],
    );
    addTearDown(container.dispose);

    final controller = container.read(chatControllerProvider.notifier);
    await controller.sendMessage('Test');

    controller.clearError();
    expect(container.read(chatControllerProvider).errorMessage, isNull);
    expect(container.read(chatControllerProvider).messages, hasLength(2));

    controller.clearChat();
    expect(container.read(chatControllerProvider).messages, isEmpty);
  });
}
