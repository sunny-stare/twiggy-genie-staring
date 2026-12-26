export type InlineToken =
  | { type: "text"; value: string }
  | { type: "bold"; value: string }
  | { type: "italic"; value: string }
  | { type: "code"; value: string };

export type MarkdownBlock =
  | { type: "heading"; level: 3 | 4; tokens: InlineToken[] }
  | { type: "paragraph"; tokens: InlineToken[] }
  | { type: "ul"; items: InlineToken[][] }
  | { type: "ol"; start?: number; items: InlineToken[][] };

const INLINE_RE = /(`[^`\n]+`|\*\*[^*\n]+?\*\*|(?<!\*)\*[^*\s](?:[^*\n]*?[^*\s])?\*(?!\*))/g;

export function parseInlineMarkdown(input: string): InlineToken[] {
  const tokens: InlineToken[] = [];
  let lastIndex = 0;

  for (const match of input.matchAll(INLINE_RE)) {
    const start = match.index ?? 0;
    if (start > lastIndex) {
      tokens.push({ type: "text", value: input.slice(lastIndex, start) });
    }
    const raw = match[0];
    if (raw.startsWith("`") && raw.endsWith("`") && raw.length >= 2) {
      tokens.push({ type: "code", value: raw.slice(1, -1) });
    } else if (raw.startsWith("**") && raw.endsWith("**") && raw.length >= 4) {
      tokens.push({ type: "bold", value: raw.slice(2, -2) });
    } else if (raw.startsWith("*") && raw.endsWith("*") && raw.length >= 2) {
      tokens.push({ type: "italic", value: raw.slice(1, -1) });
    } else {
      tokens.push({ type: "text", value: raw });
    }
    lastIndex = start + raw.length;
  }

  if (lastIndex < input.length) {
    tokens.push({ type: "text", value: input.slice(lastIndex) });
  }

  return tokens.length > 0 ? tokens : [{ type: "text", value: input }];
}

const HEADING_RE = /^\s*(#{1,4})\s+(.*)$/;
const BULLET_RE = /^\s*[-*•]\s+(.*)$/;
const ORDERED_RE = /^\s*(\d+)[.)]\s+(.*)$/;

export function parseMarkdownBlocks(input: string): MarkdownBlock[] {
  const lines = input.replace(/\r\n/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  let paragraphLines: string[] = [];
  let listType: "ul" | "ol" | null = null;
  let listStart: number | undefined;
  let listItems: InlineToken[][] = [];

  function flushParagraph() {
    if (paragraphLines.length === 0) return;
    blocks.push({
      type: "paragraph",
      tokens: parseInlineMarkdown(paragraphLines.join("\n")),
    });
    paragraphLines = [];
  }

  function flushList() {
    if (!listType || listItems.length === 0) return;
    if (listType === "ol") {
      blocks.push({
        type: "ol",
        ...(listStart !== undefined && listStart !== 1 ? { start: listStart } : {}),
        items: listItems,
      });
    } else {
      blocks.push({ type: "ul", items: listItems });
    }
    listType = null;
    listStart = undefined;
    listItems = [];
  }

  for (const line of lines) {
    if (!line.trim()) {
      flushParagraph();
      flushList();
      continue;
    }

    const headingMatch = line.match(HEADING_RE);
    if (headingMatch) {
      flushParagraph();
      flushList();
      blocks.push({
        type: "heading",
        level: headingMatch[1].length <= 2 ? 3 : 4,
        tokens: parseInlineMarkdown(headingMatch[2].trim()),
      });
      continue;
    }

    const bulletMatch = line.match(BULLET_RE);
    if (bulletMatch) {
      flushParagraph();
      if (listType !== "ul") {
        flushList();
        listType = "ul";
      }
      listItems.push(parseInlineMarkdown(bulletMatch[1]));
      continue;
    }

    const orderedMatch = line.match(ORDERED_RE);
    if (orderedMatch) {
      flushParagraph();
      if (listType !== "ol") {
        flushList();
        listType = "ol";
        const parsedStart = Number.parseInt(orderedMatch[1], 10);
        listStart = Number.isFinite(parsedStart) && parsedStart > 0 ? parsedStart : 1;
      }
      listItems.push(parseInlineMarkdown(orderedMatch[2]));
      continue;
    }

    flushList();
    paragraphLines.push(line);
  }

  flushParagraph();
  flushList();

  return blocks;
}
