import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:upb_assistant/features/chat/data/chat_api_client.dart';
import 'package:upb_assistant/features/chat/data/chat_models.dart';
import 'package:upb_assistant/features/chat/presentation/chat_state.dart';

class ChatController extends Notifier<ChatState> {
  int _nextId = 0;

  @override
  ChatState build() => const ChatState();

  String _createId() => 'msg-${++_nextId}';

  Future<void> sendMessage(String rawQuestion) async {
    final question = rawQuestion.trim();
    if (question.isEmpty || state.isSending) {
      return;
    }

    final userMessage = ChatMessage(
      id: _createId(),
      role: MessageRole.user,
      text: question,
    );
    final assistantId = _createId();
    final assistantPlaceholder = ChatMessage(
      id: assistantId,
      role: MessageRole.assistant,
      text: '',
      isStreaming: true,
    );

    state = state.copyWith(
      messages: [...state.messages, userMessage, assistantPlaceholder],
      isSending: true,
      clearError: true,
    );

    final apiClient = ref.read(chatApiClientProvider);

    try {
      await for (final event in apiClient.streamMessage(question)) {
        if (!ref.mounted) {
          return;
        }
        switch (event) {
          case CitationsEvent(:final citations):
            _updateMessage(
              assistantId,
              (msg) => msg.copyWith(citations: citations),
            );
          case DeltaEvent(:final text):
            _updateMessage(
              assistantId,
              (msg) => msg.copyWith(text: msg.text + text),
            );
          case DoneEvent():
            _updateMessage(
              assistantId,
              (msg) => msg.copyWith(isStreaming: false),
            );
          case ErrorEvent(:final detail):
            _handleFailure(assistantId, detail);
        }
      }
    } on ChatApiException catch (error) {
      if (!ref.mounted) {
        return;
      }
      _handleFailure(assistantId, _formatApiError(error));
    } catch (_) {
      if (!ref.mounted) {
        return;
      }
      _handleFailure(assistantId, 'Something went wrong. Please try again.');
    } finally {
      if (ref.mounted) {
        _finishStreaming(assistantId);
      }
    }
  }

  void clearError() {
    state = state.copyWith(clearError: true);
  }

  void clearChat() {
    if (state.isSending) {
      return;
    }
    state = const ChatState();
  }

  void _updateMessage(
    String id,
    ChatMessage Function(ChatMessage message) transform,
  ) {
    final updated = [
      for (final message in state.messages)
        if (message.id == id) transform(message) else message,
    ];
    state = state.copyWith(messages: updated);
  }

  void _handleFailure(String assistantId, String message) {
    final updated = <ChatMessage>[];
    for (final item in state.messages) {
      if (item.id != assistantId) {
        updated.add(item);
      } else if (item.text.isNotEmpty) {
        updated.add(item.copyWith(isStreaming: false));
      }
    }
    state = state.copyWith(
      messages: updated,
      isSending: false,
      errorMessage: message,
    );
  }

  void _finishStreaming(String assistantId) {
    final updated = [
      for (final message in state.messages)
        if (message.id == assistantId && message.isStreaming)
          message.copyWith(isStreaming: false)
        else
          message,
    ];
    state = state.copyWith(messages: updated, isSending: false);
  }

  String _formatApiError(ChatApiException error) {
    if (error.statusCode == 429 && error.retryAfterSeconds != null) {
      return '${error.message} Try again in ${error.retryAfterSeconds}s.';
    }
    return error.message;
  }
}

final chatControllerProvider = NotifierProvider<ChatController, ChatState>(
  ChatController.new,
);
