import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;

import 'package:upb_assistant/core/config/app_config.dart';
import 'package:upb_assistant/core/network/http_client_factory.dart';
import 'package:upb_assistant/features/chat/data/chat_models.dart';

class ChatApiException implements Exception {
  const ChatApiException(
    this.message, {
    this.statusCode,
    this.retryAfterSeconds,
  });

  final String message;
  final int? statusCode;
  final int? retryAfterSeconds;

  @override
  String toString() => 'ChatApiException($statusCode): $message';
}

class ChatApiClient {
  ChatApiClient({required String baseUrl, http.Client? client})
    : baseUrl = baseUrl.replaceFirst(RegExp(r'/+$'), ''),
      _client = client ?? createHttpClient(),
      _ownsClient = client == null;

  final String baseUrl;
  final http.Client _client;
  final bool _ownsClient;

  Uri _uri(String path) => Uri.parse('$baseUrl$path');

  Future<bool> checkHealth() async {
    try {
      final response = await _client.get(_uri('/health'));
      return response.statusCode == 200;
    } on http.ClientException {
      return false;
    }
  }

  Future<ChatResponse> sendMessage(String question) async {
    final http.Response response;
    try {
      response = await _client.post(
        _uri('/api/v1/chat'),
        headers: const {
          'Content-Type': 'application/json',
          'Accept': 'application/json',
        },
        body: jsonEncode(ChatRequest(question: question).toJson()),
      );
    } on http.ClientException catch (error) {
      throw ChatApiException('Network error: ${error.message}');
    }

    final body = utf8.decode(response.bodyBytes);
    if (response.statusCode != 200) {
      throw _buildHttpException(response.statusCode, body, response.headers);
    }

    final decoded = jsonDecode(body) as Map<String, dynamic>;
    return ChatResponse.fromJson(decoded);
  }

  Stream<ChatStreamEvent> streamMessage(String question) async* {
    final request = http.Request('POST', _uri('/api/v1/chat/stream'))
      ..headers['Content-Type'] = 'application/json'
      ..headers['Accept'] = 'text/event-stream'
      ..body = jsonEncode(ChatRequest(question: question).toJson());

    final http.StreamedResponse response;
    try {
      response = await _client.send(request);
    } on http.ClientException catch (error) {
      throw ChatApiException('Network error: ${error.message}');
    }

    if (response.statusCode != 200) {
      final body = await response.stream.bytesToString();
      throw _buildHttpException(response.statusCode, body, response.headers);
    }

    String? currentEvent;
    final dataLines = <String>[];

    final lines = response.stream
        .transform(utf8.decoder)
        .transform(const LineSplitter());

    await for (final line in lines) {
      if (line.isEmpty) {
        final parsed = _parseSseFrame(currentEvent, dataLines);
        currentEvent = null;
        dataLines.clear();
        if (parsed != null) {
          yield parsed;
        }
        continue;
      }

      if (line.startsWith(':')) {
        continue;
      }
      if (line.startsWith('event:')) {
        currentEvent = line.substring(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.add(line.substring(5).trimLeft());
      }
    }

    final trailing = _parseSseFrame(currentEvent, dataLines);
    if (trailing != null) {
      yield trailing;
    }
  }

  void close() {
    if (_ownsClient) {
      _client.close();
    }
  }

  ChatStreamEvent? _parseSseFrame(String? eventName, List<String> dataLines) {
    if (eventName == null || dataLines.isEmpty) {
      return null;
    }
    final decoded = jsonDecode(dataLines.join('\n')) as Map<String, dynamic>;
    return ChatStreamEvent.fromSse(eventName, decoded);
  }

  ChatApiException _buildHttpException(
    int statusCode,
    String body,
    Map<String, String> headers,
  ) {
    return ChatApiException(
      _extractErrorMessage(body, statusCode),
      statusCode: statusCode,
      retryAfterSeconds: _parseRetryAfter(headers),
    );
  }

  String _extractErrorMessage(String body, int statusCode) {
    if (body.isNotEmpty) {
      try {
        final decoded = jsonDecode(body);
        if (decoded is Map<String, dynamic>) {
          final detail = decoded['detail'];
          if (detail is String && detail.isNotEmpty) {
            return detail;
          }
          if (detail is List && detail.isNotEmpty) {
            final first = detail.first;
            if (first is Map<String, dynamic> && first['msg'] is String) {
              return first['msg'] as String;
            }
          }
        }
      } on FormatException {
        // Non-JSON error response; fall back to status code message.
      }
    }
    return 'Request failed (HTTP $statusCode).';
  }

  int? _parseRetryAfter(Map<String, String> headers) {
    for (final entry in headers.entries) {
      if (entry.key.toLowerCase() == 'retry-after') {
        return int.tryParse(entry.value.trim());
      }
    }
    return null;
  }
}

final chatApiClientProvider = Provider<ChatApiClient>((ref) {
  final config = ref.watch(appConfigProvider);
  final client = ChatApiClient(baseUrl: config.apiBaseUrl);
  ref.onDispose(client.close);
  return client;
});
