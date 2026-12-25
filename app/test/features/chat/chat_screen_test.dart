import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'package:upb_assistant/app.dart';
import 'package:upb_assistant/core/theme/app_theme.dart';
import 'package:upb_assistant/features/chat/data/chat_api_client.dart';
import 'package:upb_assistant/features/chat/data/chat_models.dart';
import 'package:upb_assistant/features/chat/presentation/chat_screen.dart';
import 'package:upb_assistant/features/chat/presentation/empty_chat_view.dart';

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

Widget _buildChatTestApp({
  required ChatApiClient apiClient,
  Future<void> Function(Uri uri)? onOpenUrl,
}) {
  return ProviderScope(
    overrides: [chatApiClientProvider.overrideWithValue(apiClient)],
    child: MaterialApp(
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      home: ChatScreen(onOpenUrl: onOpenUrl),
    ),
  );
}

void main() {
  testWidgets('shows PT/EN starter prompts and sends tapped prompt', (
    tester,
  ) async {
    final fakeClient = _FakeChatApiClient(
      (_) => Stream<ChatStreamEvent>.fromIterable(const [
        DeltaEvent('Open id.unipb.pt to configure MFA.'),
        DoneEvent(),
      ]),
    );

    await tester.pumpWidget(_buildChatTestApp(apiClient: fakeClient));

    expect(find.text('How can I help you today?'), findsOneWidget);
    expect(find.text('EN'), findsWidgets);
    expect(find.text('PT'), findsWidgets);

    final firstPrompt = defaultStarterPrompts.first.question;
    final promptFinder = find.text(firstPrompt);
    await tester.ensureVisible(promptFinder);
    await tester.tap(promptFinder);
    await tester.pumpAndSettle();

    expect(fakeClient.sentQuestions, [firstPrompt]);
    expect(find.text('How can I help you today?'), findsNothing);
    expect(find.text(firstPrompt), findsOneWidget);
    expect(
      find.textContaining('Open id.unipb.pt to configure MFA.'),
      findsOneWidget,
    );
  });

  testWidgets('streams response, renders Markdown, and opens citation link', (
    tester,
  ) async {
    final controller = StreamController<ChatStreamEvent>();
    addTearDown(() async {
      if (!controller.isClosed) {
        await controller.close();
      }
    });

    final fakeClient = _FakeChatApiClient((_) => controller.stream);
    final openedUrls = <Uri>[];

    await tester.pumpWidget(
      _buildChatTestApp(
        apiClient: fakeClient,
        onOpenUrl: (uri) async => openedUrls.add(uri),
      ),
    );

    await tester.enterText(find.byType(TextField), 'How do I enable MFA?');
    await tester.pump();
    await tester.tap(find.byTooltip('Send message'));
    await tester.pump();

    expect(find.text('Searching UPB sources...'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsWidgets);

    controller.add(
      const CitationsEvent([
        Citation(
          index: 1,
          title: 'UPB MFA Guide',
          url: 'https://wiki.unipb.pt/en/ccom/public/MFA',
          sourceType: 'pdf',
          pageNumber: 2,
        ),
      ]),
    );
    controller.add(const DeltaEvent('Use **id.unipb.pt** to enable MFA [1].'));
    await tester.pump();

    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    expect(
      find.textContaining('Use id.unipb.pt to enable MFA [1].'),
      findsOneWidget,
    );
    expect(find.textContaining('**'), findsNothing);
    expect(find.text('[1]'), findsOneWidget);
    expect(find.text('UPB MFA Guide'), findsOneWidget);
    expect(find.text('p. 2'), findsOneWidget);

    controller.add(const DoneEvent());
    await controller.close();
    await tester.pumpAndSettle();

    expect(find.byType(LinearProgressIndicator), findsNothing);

    final citationFinder = find.text('UPB MFA Guide');
    await tester.ensureVisible(citationFinder);
    await tester.tap(citationFinder);
    await tester.pump();

    expect(openedUrls, [Uri.parse('https://wiki.unipb.pt/en/ccom/public/MFA')]);
  });

  testWidgets('shows error banner on failure and dismisses it', (tester) async {
    final fakeClient = _FakeChatApiClient(
      (_) => Stream<ChatStreamEvent>.error(
        const ChatApiException(
          'Rate limit exceeded.',
          statusCode: 429,
          retryAfterSeconds: 15,
        ),
      ),
    );

    await tester.pumpWidget(_buildChatTestApp(apiClient: fakeClient));

    await tester.enterText(find.byType(TextField), 'Library hours?');
    await tester.pump();
    await tester.tap(find.byTooltip('Send message'));
    await tester.pumpAndSettle();

    expect(find.text('Rate limit exceeded. Try again in 15s.'), findsOneWidget);

    await tester.tap(find.byTooltip('Dismiss error'));
    await tester.pumpAndSettle();

    expect(find.text('Rate limit exceeded. Try again in 15s.'), findsNothing);
  });

  testWidgets('clear chat returns to empty state with starter prompts', (
    tester,
  ) async {
    final fakeClient = _FakeChatApiClient(
      (_) => Stream<ChatStreamEvent>.fromIterable(const [
        DeltaEvent('Secretaria opens at 09:00.'),
        DoneEvent(),
      ]),
    );

    await tester.pumpWidget(_buildChatTestApp(apiClient: fakeClient));

    await tester.enterText(find.byType(TextField), 'Secretaria hours?');
    await tester.pump();
    await tester.tap(find.byTooltip('Send message'));
    await tester.pumpAndSettle();

    expect(find.byTooltip('Clear chat'), findsOneWidget);

    await tester.tap(find.byTooltip('Clear chat'));
    await tester.pumpAndSettle();

    expect(find.text('How can I help you today?'), findsOneWidget);
    expect(find.byTooltip('Clear chat'), findsNothing);
  });

  testWidgets('theme toggle switches between light and dark mode', (
    tester,
  ) async {
    await tester.pumpWidget(const ProviderScope(child: UpbAssistantApp()));

    Brightness currentBrightness() =>
        Theme.of(tester.element(find.byType(Scaffold))).brightness;

    expect(currentBrightness(), Brightness.light);
    expect(find.byTooltip('Switch to dark mode'), findsOneWidget);

    await tester.tap(find.byTooltip('Switch to dark mode'));
    await tester.pumpAndSettle();

    expect(currentBrightness(), Brightness.dark);
    expect(find.byTooltip('Switch to light mode'), findsOneWidget);

    await tester.tap(find.byTooltip('Switch to light mode'));
    await tester.pumpAndSettle();

    expect(currentBrightness(), Brightness.light);
  });
}
