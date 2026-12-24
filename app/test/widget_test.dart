import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:upb_assistant/app.dart';
import 'package:upb_assistant/core/config/app_config.dart';

void main() {
  test('AppConfig uses 10.0.2.2 on Android and localhost on Web', () {
    expect(
      AppConfig.defaultApiBaseUrl(
        isWeb: false,
        platform: TargetPlatform.android,
      ),
      'http://10.0.2.2:8000',
    );
    expect(
      AppConfig.defaultApiBaseUrl(
        isWeb: true,
        platform: TargetPlatform.android,
      ),
      'http://localhost:8000',
    );
  });

  testWidgets('UpbAssistantApp renders chat screen title', (tester) async {
    await tester.pumpWidget(
      const ProviderScope(
        child: UpbAssistantApp(),
      ),
    );

    expect(find.text('UPB Academic Assistant'), findsOneWidget);
  });
}