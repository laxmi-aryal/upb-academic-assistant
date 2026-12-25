import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import 'package:upb_assistant/core/theme/app_theme.dart';
import 'package:upb_assistant/features/chat/presentation/chat_screen.dart';

class UpbAssistantApp extends ConsumerWidget {
  const UpbAssistantApp({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final themeMode = ref.watch(themeModeProvider);

    return MaterialApp(
      title: 'UPB Academic Assistant',
      debugShowCheckedModeBanner: false,
      theme: AppTheme.light(),
      darkTheme: AppTheme.dark(),
      themeMode: themeMode,
      home: const ChatScreen(),
    );
  }
}
