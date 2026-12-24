import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

class AppConfig {
  const AppConfig({required this.apiBaseUrl});

  factory AppConfig.fromEnvironment() {
    const envBaseUrl = String.fromEnvironment('API_BASE_URL');
    final rawUrl = envBaseUrl.isNotEmpty ? envBaseUrl : defaultApiBaseUrl();
    return AppConfig(apiBaseUrl: _stripTrailingSlashes(rawUrl));
  }

  final String apiBaseUrl;

  static String defaultApiBaseUrl({
    bool isWeb = kIsWeb,
    TargetPlatform? platform,
  }) {
    final target = platform ?? defaultTargetPlatform;
    if (!isWeb && target == TargetPlatform.android) {
      return 'http://10.0.2.2:8000';
    }
    return 'http://localhost:8000';
  }

  static String _stripTrailingSlashes(String url) {
    return url.replaceFirst(RegExp(r'/+$'), '');
  }
}

final appConfigProvider = Provider<AppConfig>((ref) {
  return AppConfig.fromEnvironment();
});
