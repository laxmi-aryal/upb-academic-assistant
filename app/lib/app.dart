import 'package:material_ui/material_ui.dart';

import 'package:upb_assistant/features/chat/presentation/chat_screen.dart';

class UpbAssistantApp extends StatelessWidget {
  const UpbAssistantApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'UPB Academic Assistant',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF8B1D41)),
        useMaterial3: true,
      ),
      home: const ChatScreen(),
    );
  }
}
