import React from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';

/**
 * Lớp "chất điện ảnh" phủ lên nền: vignette (tối nhẹ ở góc, mắt dồn vào giữa) + hạt phim
 * (xóa cảm giác ảnh stock phẳng). Cả hai là hàm thuần theo số khung hình nên dựng lại luôn ra cùng kết quả.
 * Ý tưởng kỹ thuật tham khảo từ video-shotcraft (Apache-2.0), viết lại cho video thuyết minh.
 */

const TILE = 256;
const GRAIN_VARIANTS = 6;

// Tạo sẵn vài ô nhiễm khác seed, đổi ô mỗi 2 khung hình thì hạt "nhảy" như phim thật
const grainTile = (seed: number) => {
  const svg =
    `<svg xmlns='http://www.w3.org/2000/svg' width='${TILE}' height='${TILE}'>` +
    `<filter id='n' x='0' y='0' width='100%' height='100%'>` +
    `<feTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' seed='${seed}' stitchTiles='stitch'/>` +
    `<feColorMatrix type='saturate' values='0'/></filter>` +
    `<rect width='100%' height='100%' filter='url(#n)'/></svg>`;
  return `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`;
};

const TILES = Array.from({length: GRAIN_VARIANTS}, (_, i) => grainTile(i + 1));

// Hàm băm đơn giản, tất định (không dùng Math.random vì render song song sẽ ra kết quả khác nhau)
const hash = (n: number) => {
  const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
};

export const Vignette: React.FC<{strength?: number}> = ({strength = 0.38}) => (
  <AbsoluteFill
    style={{
      pointerEvents: 'none',
      background:
        `radial-gradient(ellipse 75% 75% at 50% 48%, rgba(8,9,14,0) 52%, ` +
        `rgba(8,9,14,${(strength * 0.35).toFixed(3)}) 76%, rgba(8,9,14,${strength.toFixed(3)}) 100%)`,
    }}
  />
);

export const Grain: React.FC<{opacity?: number}> = ({opacity = 0.07}) => {
  const frame = useCurrentFrame();
  const k = Math.floor(frame / 2);
  return (
    <AbsoluteFill
      style={{
        pointerEvents: 'none',
        opacity,
        mixBlendMode: 'overlay',
        backgroundImage: TILES[k % GRAIN_VARIANTS],
        backgroundSize: `${TILE}px ${TILE}px`,
        backgroundPosition: `${Math.floor(hash(k * 3 + 1) * TILE)}px ${Math.floor(hash(k * 7 + 2) * TILE)}px`,
      }}
    />
  );
};

// Vệt sáng ấm quét qua đầu mỗi cảnh (như ánh sáng lọt vào ống kính phim): mạnh nhất khoảng 0,6 giây rồi tan.
// Dùng screen blend nên chỉ làm sáng, không che chữ phụ đề (phụ đề vẽ sau lớp này).
const LEAK_SECONDS = 1.8;

export const LightLeak: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = Math.min(1, Math.max(0, frame / (LEAK_SECONDS * fps)));
  if (t <= 0 || t >= 1) return null;
  const envelope = Math.pow(Math.sin(Math.PI * t), 1.4) * 0.62;
  const x = -25 + t * 135; // % chiều rộng: từ ngoài trái quét sang phải
  return (
    <AbsoluteFill style={{pointerEvents: 'none', mixBlendMode: 'screen', opacity: envelope}}>
      <AbsoluteFill
        style={{
          background:
            `radial-gradient(ellipse 38% 85% at ${x.toFixed(1)}% 38%, rgba(255,150,60,0.95), rgba(255,90,60,0) 70%),` +
            `radial-gradient(ellipse 26% 70% at ${(x - 14).toFixed(1)}% 70%, rgba(255,70,120,0.75), rgba(255,70,120,0) 70%)`,
        }}
      />
    </AbsoluteFill>
  );
};

export const Polish: React.FC<{lightLeak?: boolean}> = ({lightLeak = false}) => (
  <>
    {lightLeak ? <LightLeak /> : null}
    <Vignette />
    <Grain />
  </>
);
