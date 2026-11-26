import React from 'react';
import {AbsoluteFill, Easing, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {Caption, CaptionStyle} from './types';

const FONT_STACK =
  "'Noto Sans', 'Noto Sans CJK JP', 'Noto Sans CJK KR', 'Noto Sans CJK SC', 'DejaVu Sans', Arial, sans-serif";

// Kiểu phụ đề giữ như bản ffmpeg (src/visuals.py) để hai renderer nhìn giống nhau
const CAPTION_SIZE = {landscape: 0.032, portrait: 0.048}; // theo chiều rộng khung
const CAPTION_BOTTOM = {landscape: 0.07, portrait: 0.16}; // theo chiều cao khung
const CAPTION_BOX_ALPHA = 150 / 255;

const HIGHLIGHT = '#FFD84D';
const POP_SPRING = {damping: 12, stiffness: 220, mass: 0.5};

// Kiểu 'blur': độ rõ, độ mờ và độ trượt cùng đi theo MỘT tiến độ p (cùng một đường cong) nên từ "nổi lên từ vùng mờ",
// không phải trượt vào rồi mới mờ dần. Ý tưởng kỹ thuật tham khảo từ video-shotcraft (Apache-2.0).
const BLUR_EASE = Easing.bezier(0.22, 1, 0.36, 1);
const BLUR_WORD_SECONDS = 0.6;
const BLUR_MAX_PX = 0.22; // theo cỡ chữ
const BLUR_RISE_EM = 0.38;

// Các kiểu chạy riêng từng từ theo giọng đọc. Ý tưởng kỹ thuật tham khảo thư viện thẻ typography của
// video-shotcraft (Apache-2.0): split-text-stagger, karaoke-fill-sync,
// typewriter, marker-underline-title. Mã viết lại cho phụ đề đọc theo lời.
export const WORD_STYLES: CaptionStyle[] = [
  'karaoke',
  'words',
  'blur',
  'rise',
  'fill',
  'type',
  'marker',
];
type WordStyle = 'karaoke' | 'words' | 'blur' | 'rise' | 'fill' | 'type' | 'marker';

const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
const RISE_EASE = Easing.out(Easing.back(1.2)); // trồi lên có nảy nhẹ ~10%
const OUT_CUBIC = Easing.out(Easing.cubic);
// Mép nham nhở nhẹ cho nét bút dạ quang, khỏi giống một thanh CSS thẳng tắp
const MARKER_CLIP = 'polygon(0 14%, 3% 0, 96% 8%, 100% 2%, 100% 90%, 97% 100%, 4% 92%, 0 100%)';

type Word = {text: string; start: number; end: number};

/**
 * Python chỉ cho thời gian cả câu phụ đề, không có thời gian từng từ. Ở đây chia đều theo độ dài chữ
 * (giọng đọc đọc từ dài lâu hơn từ ngắn) trong khoảng giọng đọc thật sự còn nói; đoạn lặng cuối cảnh
 * không được tính, nếu không các từ cuối sẽ sáng trễ.
 */
export const splitWords = (caption: Caption, speechEnd?: number) => {
  const text = caption.text.trim();
  const spaced = /\s/.test(text);
  // Tiếng Nhật/Trung không có dấu cách: tách theo từng ký tự
  const tokens = spaced ? text.split(/\s+/) : Array.from(text);
  const end =
    speechEnd !== undefined && speechEnd > caption.start
      ? Math.min(caption.end, speechEnd)
      : caption.end;
  const weights = tokens.map((t) => Math.max(1, Array.from(t).length) + (spaced ? 0.5 : 0));
  const sum = weights.reduce((a, b) => a + b, 0);
  const words: Word[] = [];
  let cursor = caption.start;
  tokens.forEach((token, i) => {
    const next = cursor + ((end - caption.start) * weights[i]) / sum;
    words.push({text: token, start: cursor, end: next});
    cursor = next;
  });
  return {words, spaced};
};

type Props = {
  captions: Caption[];
  style: CaptionStyle;
  /** Giây, tính từ đầu cảnh: lúc giọng đọc nói xong */
  speechEnd?: number;
};

export const Captions: React.FC<Props> = ({captions, style, speechEnd}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const t = frame / fps;
  const current = captions.find((c) => t >= c.start && t < c.end);
  if (!current) {
    return null;
  }

  const mode = height >= width ? 'portrait' : 'landscape'; // khung vuông dùng cỡ chữ của khung dọc
  const fontSize = Math.round(width * CAPTION_SIZE[mode]);
  const shadow = Math.max(2, Math.round(fontSize / 28));
  const startFrame = Math.round(current.start * fps);

  // Hiệu ứng cho cả khối chữ (fade, pop). karaoke và words chạy riêng từng từ.
  let boxOpacity = 1;
  let boxScale = 1;
  if (style === 'fade') {
    boxOpacity = interpolate(frame, [startFrame, startFrame + 5], [0, 1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
  } else if (style === 'pop') {
    const s = spring({frame: Math.max(0, frame - startFrame), fps, config: POP_SPRING});
    boxScale = 0.8 + 0.2 * s;
    boxOpacity = interpolate(frame, [startFrame, startFrame + 3], [0, 1], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
  }

  const content =
    WORD_STYLES.includes(style) ? (
      <WordsLine
        caption={current}
        style={style as WordStyle}
        speechEnd={speechEnd}
        frame={frame}
        fps={fps}
        fontSize={fontSize}
      />
    ) : (
      current.text
    );

  return (
    <AbsoluteFill
      style={{
        justifyContent: 'flex-end',
        alignItems: 'center',
        paddingBottom: Math.round(height * CAPTION_BOTTOM[mode]),
        paddingLeft: Math.round(width * 0.08),
        paddingRight: Math.round(width * 0.08),
      }}
    >
      <div
        style={{
          opacity: boxOpacity,
          transform: `scale(${boxScale})`,
          fontFamily: FONT_STACK,
          fontWeight: 700,
          fontSize,
          lineHeight: 1.35,
          color: 'white',
          textAlign: 'center',
          textWrap: 'balance',
          textShadow: `${shadow}px ${shadow}px 0 rgba(0,0,0,1)`,
          background: `rgba(0,0,0,${CAPTION_BOX_ALPHA})`,
          borderRadius: Math.round(fontSize * 0.4),
          padding: `${Math.round(fontSize * 0.35)}px ${Math.round(fontSize * 0.7)}px`,
        }}
      >
        {content}
      </div>
    </AbsoluteFill>
  );
};

/**
 * Chọn "từ khóa" của câu để nhấn mạnh (kiểu marker và sweep): từ dài nhất, nếu bằng nhau thì lấy từ ở sau
 * (ý chính thường nằm cuối câu). Tiếng Nhật/Trung không có dấu cách nên lấy ba ký tự cuối.
 */
const keyIndices = (words: Word[], spaced: boolean): Set<number> => {
  const keys = new Set<number>();
  if (words.length === 0) return keys;
  if (!spaced) {
    for (let i = Math.max(0, words.length - 3); i < words.length; i++) keys.add(i);
    return keys;
  }
  let best = 0;
  let bestLen = -1;
  words.forEach((w, i) => {
    const len = Array.from(w.text.replace(/[^\p{L}\p{N}]/gu, '')).length;
    if (len >= bestLen) {
      best = i;
      bestLen = len;
    }
  });
  keys.add(best);
  return keys;
};

// Kiểu 'type': mỗi chữ cái hiện đúng khung hình của nó, con trỏ đi theo. Chữ chưa hiện vẫn chiếm chỗ (opacity 0)
// và con trỏ không chiếm chỗ (rộng 0), nên dòng chữ không bị nhảy khi gõ.
const TypeLine: React.FC<{words: Word[]; spaced: boolean; frame: number; fps: number}> = ({
  words,
  spaced,
  frame,
  fps,
}) => {
  const items = words.map((w) => {
    const chars = Array.from(w.text);
    const dur = w.end - w.start;
    return chars.map((c, ci) => ({c, at: Math.round((w.start + (dur * ci) / chars.length) * fps)}));
  });
  const flat = items.flat();
  let last = -1;
  flat.forEach((x, k) => {
    if (frame >= x.at) last = k;
  });
  const sinceLast = last >= 0 ? frame - flat[last].at : frame;
  const typing = last >= 0 && sinceLast < Math.round(0.25 * fps);
  const cursorOn = typing || Math.floor(frame / Math.max(1, Math.round(0.25 * fps))) % 2 === 0;
  const cursor = cursorOn ? (
    <span style={{position: 'relative', display: 'inline-block', width: 0}}>
      <span
        style={{
          position: 'absolute',
          left: '0.04em',
          top: '0.18em',
          width: '0.09em',
          height: '1.05em',
          background: HIGHLIGHT,
        }}
      />
    </span>
  ) : null;

  let k = 0;
  return (
    <>
      {last < 0 ? cursor : null}
      {items.map((chars, wi) => (
        <React.Fragment key={wi}>
          {spaced && wi > 0 ? ' ' : null}
          {/* nowrap giữ nguyên cả từ trên một dòng, nếu không trình duyệt có thể ngắt giữa các chữ */}
          <span style={{display: 'inline-block', whiteSpace: 'nowrap'}}>
            {chars.map((x) => {
              const idx = k++;
              return (
                <React.Fragment key={idx}>
                  <span style={{opacity: frame >= x.at ? 1 : 0}}>{x.c}</span>
                  {idx === last ? cursor : null}
                </React.Fragment>
              );
            })}
          </span>
        </React.Fragment>
      ))}
    </>
  );
};

const WordsLine: React.FC<{
  caption: Caption;
  style: WordStyle;
  speechEnd?: number;
  frame: number;
  fps: number;
  fontSize: number;
}> = ({caption, style, speechEnd, frame, fps, fontSize}) => {
  const {words, spaced} = splitWords(caption, speechEnd);
  const t = frame / fps;

  if (style === 'type') {
    return <TypeLine words={words} spaced={spaced} frame={frame} fps={fps} />;
  }

  const keys = keyIndices(words, spaced);

  return (
    <>
      {words.map((w, i) => {
        const wordFrame = Math.round(w.start * fps);
        const lf = frame - wordFrame; // số khung hình kể từ lúc từ này bắt đầu được đọc (âm = chưa tới)
        const s = spring({frame: Math.max(0, lf), fps, config: POP_SPRING});
        const started = t >= w.start;

        let color = 'white';
        let opacity = 1;
        let transform = 'none';
        let filter: string | undefined;
        let box: React.CSSProperties = {};
        let node: React.ReactNode = w.text;

        if (style === 'blur') {
          const p = BLUR_EASE(Math.min(1, Math.max(0, lf / (BLUR_WORD_SECONDS * fps))));
          opacity = p;
          transform = `translateY(${((1 - p) * BLUR_RISE_EM).toFixed(3)}em)`;
          filter = p < 1 ? `blur(${((1 - p) * BLUR_MAX_PX * fontSize).toFixed(2)}px)` : undefined;
        } else if (style === 'karaoke') {
          // Từ đã đọc sáng vàng; từ đang đọc phóng to rồi co về cỡ thường (không có bước nhảy khi chuyển từ)
          color = started ? HIGHLIGHT : 'white';
          transform = started ? `scale(${1 + 0.22 * (1 - s)})` : 'none';
        } else if (style === 'words') {
          // words: từ hiện dần theo giọng đọc. Từ chưa hiện vẫn chiếm chỗ nên dòng chữ không bị nhảy.
          opacity = started ? Math.min(1, s * 1.6) : 0;
          transform = `translateY(${Math.round((1 - (started ? s : 0)) * 14)}px)`;
        } else if (style === 'rise') {
          // Mỗi từ nằm trong một khung cắt; chữ trượt từ dưới đường cắt lên, nảy nhẹ rồi đứng yên
          const p = clamp01(lf / (0.5 * fps));
          const y = started ? (1 - RISE_EASE(p)) * 115 : 115;
          box = {
            overflow: 'hidden',
            verticalAlign: 'bottom',
            paddingBottom: '0.14em',
            marginBottom: '-0.14em',
            paddingRight: '0.06em',
            marginRight: '-0.06em',
          };
          node = <span style={{display: 'inline-block', transform: `translateY(${y.toFixed(2)}%)`}}>{w.text}</span>;
        } else if (style === 'fill') {
          // Hai lớp chữ chồng nhau: lớp dưới mờ, lớp trên được mặt nạ mở dần từ trái sang phải trong đúng
          // khoảng thời gian từ đó được đọc. Đang đọc thì vàng, đọc xong thì trắng.
          const pr = clamp01((t - w.start) / Math.max(1e-3, w.end - w.start));
          const e = pr * 108 - 4; // ±4% là mép mềm, ra ngoài [0,100] để đầu/cuối mở hẳn
          const mask = `linear-gradient(90deg, #000 ${(e - 4).toFixed(2)}%, transparent ${(e + 4).toFixed(2)}%)`;
          const reading = pr > 0 && pr < 1;
          box = {position: 'relative'};
          node = (
            <>
              <span style={{color: 'rgba(255,255,255,0.38)'}}>{w.text}</span>
              <span
                aria-hidden
                style={{
                  position: 'absolute',
                  left: 0,
                  top: 0,
                  whiteSpace: 'nowrap',
                  color: reading ? HIGHLIGHT : 'white',
                  maskImage: mask,
                  WebkitMaskImage: mask,
                }}
              >
                {w.text}
              </span>
            </>
          );
        } else if (style === 'marker') {
          // Từ khóa có một nét bút dạ quang quét dưới chân chữ, bắt đầu ngay sau khi từ được đọc
          opacity = started ? Math.min(1, s * 1.6) : 0;
          transform = `translateY(${Math.round((1 - (started ? s : 0)) * 14)}px)`;
          if (keys.has(i)) {
            const pr = OUT_CUBIC(clamp01((lf / fps - 0.13) / 0.33));
            box = {position: 'relative'};
            node = (
              <>
                <span
                  aria-hidden
                  style={{
                    position: 'absolute',
                    left: '-0.08em',
                    right: '-0.08em',
                    bottom: '0.12em',
                    height: '0.34em',
                    background: 'rgba(255,216,77,0.7)',
                    borderRadius: '0.12em',
                    clipPath: MARKER_CLIP,
                    transformOrigin: 'left center',
                    transform: `scaleX(${pr.toFixed(3)}) rotate(-0.6deg)`,
                  }}
                />
                <span style={{position: 'relative'}}>{w.text}</span>
              </>
            );
          }
        }

        return (
          <React.Fragment key={i}>
            {spaced && i > 0 ? ' ' : null}
            <span style={{display: 'inline-block', color, opacity, transform, filter, ...box}}>{node}</span>
          </React.Fragment>
        );
      })}
    </>
  );
};
