import 'package:flutter_test/flutter_test.dart';

import 'package:upb_assistant/features/chat/data/chat_models.dart';

void main() {
  test('ChatRequest trims question whitespace in toJson', () {
    const request = ChatRequest(question: '  How do I activate MFA?  ');

    expect(request.toJson(), {'question': 'How do I activate MFA?'});
  });

  test('ChatResponse parses answer and HTML/PDF citations from JSON', () {
    final response = ChatResponse.fromJson({
      'answer': 'Use the UPB wiki [1] and calendar [2].',
      'citations': [
        {
          'index': 1,
          'title': 'MFA Guide',
          'url': 'https://wiki.unipb.pt/en/ccom/public/MFA',
          'source_type': 'html',
          'page_number': null,
        },
        {
          'index': 2,
          'title': 'Academic Calendar',
          'url': 'https://estig.unipb.pt/calendar.pdf',
          'source_type': 'pdf',
          'page_number': 3,
        },
      ],
    });

    expect(response.answer, 'Use the UPB wiki [1] and calendar [2].');
    expect(response.citations, hasLength(2));
    expect(response.citations[0].sourceType, 'html');
    expect(response.citations[0].pageNumber, isNull);
    expect(response.citations[1].sourceType, 'pdf');
    expect(response.citations[1].pageNumber, 3);
  });

  test('ChatStreamEvent parses citations, delta, done, and error events', () {
    final citationsEvent = ChatStreamEvent.fromSse('citations', {
      'citations': [
        {
          'index': 1,
          'title': 'MFA Guide',
          'url': 'https://wiki.unipb.pt/en/ccom/public/MFA',
          'source_type': 'html',
          'page_number': null,
        },
      ],
    });
    expect(citationsEvent, isA<CitationsEvent>());
    expect((citationsEvent as CitationsEvent).citations, hasLength(1));

    final deltaEvent = ChatStreamEvent.fromSse('delta', {'text': 'Hello '});
    expect(deltaEvent, isA<DeltaEvent>());
    expect((deltaEvent as DeltaEvent).text, 'Hello ');

    final doneEvent = ChatStreamEvent.fromSse('done', {});
    expect(doneEvent, isA<DoneEvent>());

    final errorEvent = ChatStreamEvent.fromSse('error', {
      'detail': 'Stream interrupted',
    });
    expect(errorEvent, isA<ErrorEvent>());
    expect((errorEvent as ErrorEvent).detail, 'Stream interrupted');

    expect(() => ChatStreamEvent.fromSse('unknown', {}), throwsFormatException);
  });
}
