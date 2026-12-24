import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:material_ui/material_ui.dart';

import 'package:upb_assistant/app.dart';

void main() {
  runApp(
    const ProviderScope(
      child: UpbAssistantApp(),
    ),
  );
}