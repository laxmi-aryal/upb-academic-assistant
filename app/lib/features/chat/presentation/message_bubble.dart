import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:material_ui/material_ui.dart';

import 'package:upb_assistant/features/chat/presentation/chat_state.dart';
import 'package:upb_assistant/features/chat/presentation/citation_list.dart';

class MessageBubble extends StatelessWidget {
  const MessageBubble({super.key, required this.message, this.onOpenUrl});

  final ChatMessage message;
  final Future<void> Function(Uri uri)? onOpenUrl;

  @override
  Widget build(BuildContext context) {
    final isUser = message.role == MessageRole.user;
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: isUser ? 600 : 680),
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: isUser
                ? colorScheme.primary
                : colorScheme.surfaceContainerLow,
            border: isUser
                ? null
                : Border.all(color: colorScheme.outlineVariant),
            borderRadius: BorderRadius.only(
              topLeft: const Radius.circular(16),
              topRight: const Radius.circular(16),
              bottomLeft: Radius.circular(isUser ? 16 : 4),
              bottomRight: Radius.circular(isUser ? 4 : 16),
            ),
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            child: isUser
                ? Text(
                    message.text,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: colorScheme.onPrimary,
                      height: 1.4,
                    ),
                  )
                : _AssistantContent(message: message, onOpenUrl: onOpenUrl),
          ),
        ),
      ),
    );
  }
}

class _AssistantContent extends StatelessWidget {
  const _AssistantContent({required this.message, this.onOpenUrl});

  final ChatMessage message;
  final Future<void> Function(Uri uri)? onOpenUrl;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    if (message.isStreaming && message.text.isEmpty) {
      return Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const SizedBox(
            width: 16,
            height: 16,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          const SizedBox(width: 10),
          Text(
            'Searching UPB sources...',
            style: theme.textTheme.bodyMedium?.copyWith(
              color: colorScheme.onSurfaceVariant,
            ),
          ),
        ],
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        MarkdownBody(
          data: message.text,
          styleSheet: _buildMarkdownStyle(context),
          onTapLink: (_, href, _) {
            if (href != null) {
              openExternalUrl(href, onOpenUrl: onOpenUrl);
            }
          },
        ),
        if (message.isStreaming) ...[
          const SizedBox(height: 8),
          const ClipRRect(
            borderRadius: BorderRadius.all(Radius.circular(2)),
            child: LinearProgressIndicator(minHeight: 2),
          ),
        ],
        if (message.citations.isNotEmpty) ...[
          const SizedBox(height: 12),
          CitationList(citations: message.citations, onOpenUrl: onOpenUrl),
        ],
      ],
    );
  }

  MarkdownStyleSheet _buildMarkdownStyle(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final textTheme = theme.textTheme;
    final bodyStyle = textTheme.bodyMedium?.copyWith(
      color: colorScheme.onSurface,
      height: 1.45,
    );

    return MarkdownStyleSheet(
      p: bodyStyle,
      listBullet: bodyStyle,
      strong: bodyStyle?.copyWith(fontWeight: FontWeight.w600),
      em: bodyStyle?.copyWith(fontStyle: FontStyle.italic),
      h1: textTheme.titleLarge?.copyWith(color: colorScheme.onSurface),
      h2: textTheme.titleMedium?.copyWith(color: colorScheme.onSurface),
      h3: textTheme.titleSmall?.copyWith(color: colorScheme.onSurface),
      a: bodyStyle?.copyWith(
        color: colorScheme.primary,
        decoration: TextDecoration.underline,
      ),
      code: textTheme.bodySmall?.copyWith(
        fontFamily: 'monospace',
        color: colorScheme.onSurface,
        backgroundColor: colorScheme.surfaceContainerHighest,
      ),
      codeblockDecoration: BoxDecoration(
        color: colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(8),
      ),
      blockquoteDecoration: BoxDecoration(
        border: Border(left: BorderSide(color: colorScheme.primary, width: 3)),
      ),
      blockquotePadding: const EdgeInsets.only(left: 12),
    );
  }
}
