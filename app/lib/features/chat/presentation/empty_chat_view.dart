import 'package:material_ui/material_ui.dart';

class StarterPrompt {
  const StarterPrompt({required this.language, required this.question});

  final String language;
  final String question;
}

const List<StarterPrompt> defaultStarterPrompts = [
  StarterPrompt(
    language: 'EN',
    question:
        'How do I set up Multi-Factor Authentication (MFA) on id.unipb.pt?',
  ),
  StarterPrompt(
    language: 'PT',
    question:
        'Qual é o horário de funcionamento da Secretaria de Alunos da ESTiG?',
  ),
  StarterPrompt(
    language: 'EN',
    question: 'How do I log in to the IPB Library Catalog to renew books?',
  ),
  StarterPrompt(
    language: 'PT',
    question: 'Onde fica localizada a Mentoring Academy na ESTiG e qual é o seu objetivo?',
  ),
];

class EmptyChatView extends StatelessWidget {
  const EmptyChatView({
    super.key,
    required this.onSelectPrompt,
    this.prompts = defaultStarterPrompts,
  });

  final ValueChanged<String> onSelectPrompt;
  final List<StarterPrompt> prompts;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(24),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 640),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: colorScheme.primaryContainer,
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  Icons.school_outlined,
                  size: 36,
                  color: colorScheme.onPrimaryContainer,
                ),
              ),
              const SizedBox(height: 16),
              Text(
                'How can I help you today?',
                style: theme.textTheme.headlineSmall,
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              Text(
                'Ask in Portuguese or English about UPB schools, libraries, MFA, and campus services.',
                style: theme.textTheme.bodyMedium?.copyWith(
                  color: colorScheme.onSurfaceVariant,
                ),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 24),
              Wrap(
                spacing: 10,
                runSpacing: 10,
                alignment: WrapAlignment.center,
                children: [
                  for (final prompt in prompts)
                    _PromptCard(
                      prompt: prompt,
                      onTap: () => onSelectPrompt(prompt.question),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _PromptCard extends StatelessWidget {
  const _PromptCard({required this.prompt, required this.onTap});

  final StarterPrompt prompt;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;

    return ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 295),
      child: SizedBox(
        width: double.infinity,
        child: Material(
          color: colorScheme.surfaceContainerLow,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(12),
            side: BorderSide(color: colorScheme.outlineVariant),
          ),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 6,
                          vertical: 2,
                        ),
                        decoration: BoxDecoration(
                          color: colorScheme.primaryContainer,
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Text(
                          prompt.language,
                          style: theme.textTheme.labelSmall?.copyWith(
                            color: colorScheme.onPrimaryContainer,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                      Icon(
                        Icons.north_east,
                        size: 16,
                        color: colorScheme.onSurfaceVariant,
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    prompt.question,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: colorScheme.onSurface,
                      height: 1.35,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
