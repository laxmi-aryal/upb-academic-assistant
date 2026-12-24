import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:upb_assistant/features/chat/data/chat_api_client.dart';
import 'package:upb_assistant/features/chat/data/chat_models.dart';

void main() {
  test('checkHealth returns true on 200 and false on 503', () async {
    final okClient = ChatApiClient(
      baseUrl: 'http://localhost:8000',
      client: MockClient((_) async => http.Response('{"status":"ok"}', 200)),
    );
    expect(await okClient.checkHealth(), isTrue);

    final degradedClient = ChatApiClient(
      baseUrl: 'http://localhost:8000',
      client: MockClient(
        (_) async => http.Response('{"status":"degraded"}', 503),
      ),
    );
    expect(await degradedClient.checkHealth(), isFalse);
  });

  test('sendMessage posts trimmed JSON and decodes UTF-8 response', () async {
    late http.Request captured;
    final client = ChatApiClient(
      baseUrl: 'http://localhost:8000/',
      client: MockClient((request) async {
        captured = request;
        return http.Response.bytes(
          utf8.encode(
            jsonEncode({
              'answer': 'A biblioteca em Bragança abre às 9h [1].',
              'citations': [
                {
                  'index': 1,
                  'title': 'Bibliotecas UPB',
                  'url': 'https://bibliotecas.unipb.pt/',
                  'source_type': 'html',
                  'page_number': null,
                },
              ],
            }),
          ),
          200,
          headers: {'content-type': 'application/json'},
        );
      }),
    );

    final result = await client.sendMessage('  Horário da biblioteca?  ');

    expect(captured.method, 'POST');
    expect(captured.url.toString(), 'http://localhost:8000/api/v1/chat');
    expect(jsonDecode(captured.body), {'question': 'Horário da biblioteca?'});
    expect(result.answer, 'A biblioteca em Bragança abre às 9h [1].');
    expect(result.citations, hasLength(1));
  });

  test('sendMessage maps 429 detail and Retry-After header', () async {
    final client = ChatApiClient(
      baseUrl: 'http://localhost:8000',
      client: MockClient(
        (_) async => http.Response(
          jsonEncode({'detail': 'Rate limit exceeded.'}),
          429,
          headers: {'retry-after': '42'},
        ),
      ),
    );

    await expectLater(
      client.sendMessage('Hello'),
      throwsA(
        isA<ChatApiException>()
            .having((e) => e.statusCode, 'statusCode', 429)
            .having((e) => e.retryAfterSeconds, 'retryAfterSeconds', 42)
            .having((e) => e.message, 'message', 'Rate limit exceeded.'),
      ),
    );
  });

  test('streamMessage parses split SSE chunks in order', () async {
    final chunks = <List<int>>[
      utf8.encode(
        'event: citations\n'
        'data: {"citations":[{"index":1,"title":"MFA","url":"https://wiki.unipb.pt/en/ccom/public/MFA","source_type":"html","page_number":null}]}\n\n'
        'event: delta\n'
        'data: {"text":"Ol',
      ),
      utf8.encode(
        'á "}\n\n'
        'event: delta\n'
        'data: {"text":"UPB!"}\n\n'
        'event: done\n'
        'data: {}\n\n',
      ),
    ];

    final client = ChatApiClient(
      baseUrl: 'http://localhost:8000',
      client: MockClient.streaming((request, bodyStream) async {
        expect(request.url.path, '/api/v1/chat/stream');
        final body = await bodyStream.bytesToString();
        expect(jsonDecode(body), {'question': 'MFA?'});
        return http.StreamedResponse(
          Stream<List<int>>.fromIterable(chunks),
          200,
          headers: {'content-type': 'text/event-stream'},
        );
      }),
    );

    final events = await client.streamMessage('MFA?').toList();

    expect(events, hasLength(4));
    expect(events[0], isA<CitationsEvent>());
    expect((events[0] as CitationsEvent).citations.first.title, 'MFA');
    expect((events[1] as DeltaEvent).text, 'Olá ');
    expect((events[2] as DeltaEvent).text, 'UPB!');
    expect(events[3], isA<DoneEvent>());
  });

  test('streamMessage surfaces mid-stream SSE error and HTTP errors', () async {
    final sseErrorClient = ChatApiClient(
      baseUrl: 'http://localhost:8000',
      client: MockClient.streaming(
        (_, _) async => http.StreamedResponse(
          Stream<List<int>>.value(
            utf8.encode(
              'event: error\n'
              'data: {"detail":"Upstream LLM failed"}\n\n',
            ),
          ),
          200,
        ),
      ),
    );

    final events = await sseErrorClient.streamMessage('Hi').toList();
    expect(events, hasLength(1));
    expect((events.first as ErrorEvent).detail, 'Upstream LLM failed');

    final httpErrorClient = ChatApiClient(
      baseUrl: 'http://localhost:8000',
      client: MockClient.streaming(
        (_, _) async => http.StreamedResponse(
          Stream<List<int>>.value(
            utf8.encode(jsonEncode({'detail': 'Backend unavailable'})),
          ),
          503,
        ),
      ),
    );

    await expectLater(
      httpErrorClient.streamMessage('Hi').toList(),
      throwsA(
        isA<ChatApiException>()
            .having((e) => e.statusCode, 'statusCode', 503)
            .having((e) => e.message, 'message', 'Backend unavailable'),
      ),
    );
  });
}
