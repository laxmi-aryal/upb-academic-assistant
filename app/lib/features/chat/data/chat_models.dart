class ChatRequest {
  const ChatRequest({required this.question});

  final String question;

  Map<String, dynamic> toJson() => {'question': question.trim()};
}

class Citation {
  const Citation({
    required this.index,
    required this.title,
    required this.url,
    required this.sourceType,
    this.pageNumber,
  });

  factory Citation.fromJson(Map<String, dynamic> json) {
    return Citation(
      index: (json['index'] as num).toInt(),
      title: json['title'] as String,
      url: json['url'] as String,
      sourceType: json['source_type'] as String,
      pageNumber: (json['page_number'] as num?)?.toInt(),
    );
  }

  final int index;
  final String title;
  final String url;
  final String sourceType;
  final int? pageNumber;
}

class ChatResponse {
  const ChatResponse({required this.answer, required this.citations});

  factory ChatResponse.fromJson(Map<String, dynamic> json) {
    final rawCitations = json['citations'] as List<dynamic>? ?? const [];
    return ChatResponse(
      answer: json['answer'] as String,
      citations: rawCitations
          .map((item) => Citation.fromJson(item as Map<String, dynamic>))
          .toList(),
    );
  }

  final String answer;
  final List<Citation> citations;
}

sealed class ChatStreamEvent {
  const ChatStreamEvent();

  factory ChatStreamEvent.fromSse(String event, Map<String, dynamic> data) {
    switch (event) {
      case 'citations':
        final raw = data['citations'] as List<dynamic>? ?? const [];
        return CitationsEvent(
          raw
              .map((item) => Citation.fromJson(item as Map<String, dynamic>))
              .toList(),
        );
      case 'delta':
        return DeltaEvent(data['text'] as String? ?? '');
      case 'done':
        return const DoneEvent();
      case 'error':
        return ErrorEvent(data['detail'] as String? ?? 'Stream interrupted.');
      default:
        throw FormatException('Unknown SSE event: $event');
    }
  }
}

class CitationsEvent extends ChatStreamEvent {
  const CitationsEvent(this.citations);

  final List<Citation> citations;
}

class DeltaEvent extends ChatStreamEvent {
  const DeltaEvent(this.text);

  final String text;
}

class DoneEvent extends ChatStreamEvent {
  const DoneEvent();
}

class ErrorEvent extends ChatStreamEvent {
  const ErrorEvent(this.detail);

  final String detail;
}
