import { Fragment } from "react";
import { parseMarkdownBlocks, type InlineToken } from "../lib/markdown";

function renderInline(tokens: InlineToken[]) {
  return tokens.map((tok, i) => {
    if (tok.type === "bold") {
      return <strong key={i}>{tok.value}</strong>;
    }
    if (tok.type === "italic") {
      return <em key={i}>{tok.value}</em>;
    }
    if (tok.type === "code") {
      return (
        <code key={i} className="md-code">
          {tok.value}
        </code>
      );
    }
    return <Fragment key={i}>{tok.value}</Fragment>;
  });
}

export function MarkdownMessage({ text }: { text: string }) {
  const blocks = parseMarkdownBlocks(text);

  return (
    <div className="md-body">
      {blocks.map((block, idx) => {
        if (block.type === "heading") {
          if (block.level === 3) {
            return (
              <h3 key={idx} className="md-heading">
                {renderInline(block.tokens)}
              </h3>
            );
          }
          return (
            <h4 key={idx} className="md-heading md-heading-sm">
              {renderInline(block.tokens)}
            </h4>
          );
        }
        if (block.type === "ul") {
          return (
            <ul key={idx} className="md-list">
              {block.items.map((item, j) => (
                <li key={j}>{renderInline(item)}</li>
              ))}
            </ul>
          );
        }
        if (block.type === "ol") {
          return (
            <ol key={idx} start={block.start} className="md-list md-list-ordered">
              {block.items.map((item, j) => (
                <li key={j}>{renderInline(item)}</li>
              ))}
            </ol>
          );
        }
        return (
          <p key={idx} className="md-p">
            {renderInline(block.tokens)}
          </p>
        );
      })}
    </div>
  );
}
