import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import 'package:upb_assistant/core/theme/app_theme.dart';
import 'package:upb_assistant/features/chat/presentation/chat_controller.dart';
import 'package:upb_assistant/features/chat/presentation/chat_input_bar.dart';
import 'package:upb_assistant/features/chat/presentation/chat_state.dart';
import 'package:upb_assistant/features/chat/presentation/empty_chat_view.dart';
import 'package:upb_assistant/features/chat/presentation/message_bubble.dart';

class ChatScreen extends ConsumerStatefulWidget {
  const ChatScreen({super.key, this.onOpenUrl});

  final Future<void> Function(Uri uri)? onOpenUrl;

  @override
  ConsumerState<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends ConsumerState<ChatScreen> {
  final ScrollController _scrollController = ScrollController();

  @override
  void dispose() {
    _scrollController.dispose();
    super.dispose();
  }

  void _scrollToBottom({bool animate = false}) {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_scrollController.hasClients) {
        return;
      }
      final maxScroll = _scrollController.position.maxScrollExtent;
      if (animate) {
        _scrollController.animateTo(
          maxScroll,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      } else {
        _scrollController.jumpTo(maxScroll);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final chatState = ref.watch(chatControllerProvider);
    final isDark = Theme.of(context).brightness == Brightness.dark;

    ref.listen<ChatState>(chatControllerProvider, (previous, next) {
      final previousCount = previous?.messages.length ?? 0;
      if (next.messages.length > previousCount) {
        _scrollToBottom(animate: true);
      } else if (next.messages.isNotEmpty &&
          previous != null &&
          previous.messages.isNotEmpty &&
          next.messages.last.text != previous.messages.last.text) {
        _scrollToBottom();
      }
    });

    return Scaffold(
      appBar: AppBar(
        title: const Text('UPB Academic Assistant'),
        actions: [
          IconButton(
            tooltip: isDark ? 'Switch to light mode' : 'Switch to dark mode',
            onPressed: () => ref
                .read(themeModeProvider.notifier)
                .toggle(Theme.of(context).brightness),
            icon: Icon(
              isDark ? Icons.light_mode_outlined : Icons.dark_mode_outlined,
            ),
          ),
          if (chatState.messages.isNotEmpty)
            IconButton(
              tooltip: 'Clear chat',
              onPressed: chatState.isSending
                  ? null
                  : () => ref.read(chatControllerProvider.notifier).clearChat(),
              icon: const Icon(Icons.delete_outline),
            ),
        ],
      ),
      body: Column(
        children: [
          Expanded(
            child: chatState.messages.isEmpty
                ? EmptyChatView(
                    onSelectPrompt: (question) => ref
                        .read(chatControllerProvider.notifier)
                        .sendMessage(question),
                  )
                : SelectionArea(
                    child: ListView.separated(
                      controller: _scrollController,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 16,
                        vertical: 16,
                      ),
                      itemCount: chatState.messages.length,
                      separatorBuilder: (_, _) => const SizedBox(height: 12),
                      itemBuilder: (context, index) {
                        final message = chatState.messages[index];
                        return Center(
                          child: ConstrainedBox(
                            constraints: const BoxConstraints(maxWidth: 840),
                            child: MessageBubble(
                              key: ValueKey(message.id),
                              message: message,
                              onOpenUrl: widget.onOpenUrl,
                            ),
                          ),
                        );
                      },
                    ),
                  ),
          ),
          if (chatState.errorMessage != null)
            _ErrorBanner(
              message: chatState.errorMessage!,
              onDismiss: () =>
                  ref.read(chatControllerProvider.notifier).clearError(),
            ),
          ChatInputBar(
            isSending: chatState.isSending,
            onSend: (question) =>
                ref.read(chatControllerProvider.notifier).sendMessage(question),
          ),
        ],
      ),
    );
  }
}

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.message, required this.onDismiss});

  final String message;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 840),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 0, 12, 8),
          child: Material(
            color: colorScheme.errorContainer,
            borderRadius: BorderRadius.circular(10),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Row(
                children: [
                  Icon(
                    Icons.error_outline,
                    size: 18,
                    color: colorScheme.onErrorContainer,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      message,
                      style: theme.textTheme.bodySmall?.copyWith(
                        color: colorScheme.onErrorContainer,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Dismiss error',
                    onPressed: onDismiss,
                    visualDensity: VisualDensity.compact,
                    icon: Icon(
                      Icons.close,
                      size: 18,
                      color: colorScheme.onErrorContainer,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
