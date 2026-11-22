export type SystemPromptParts = {
  core: string;
  tools: string;
  skills: string;
  memory: string;
  projectRules: string;
  dynamic: string;
};

type SectionItem = {
  title: string;
  content: string;
};

export class SystemPromptBuilder {
  build(parts: SystemPromptParts): string {
    const sections: SectionItem[] = [
      { title: 'Core', content: parts.core },
      { title: 'Tools', content: parts.tools },
      { title: 'Skills', content: parts.skills },
      { title: 'Memory', content: parts.memory },
      { title: 'Project Rules', content: parts.projectRules },
      { title: 'Dynamic Context', content: parts.dynamic },
    ];

    return sections
      .map((section) => this.renderSection(section.title, section.content))
      .filter((text) => text.trim().length > 0)
      .join('\n\n');
  }

  private renderSection(title: string, content: string): string {
    const text = this.clean(content);
    if (!text) return '';
    return `## ${title}\n${text}`;
  }

  private clean(content: string): string {
    return String(content ?? '')
      .replace(/\r\n/g, '\n')
      .trim();
  }
}