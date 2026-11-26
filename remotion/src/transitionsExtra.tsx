import React from 'react';
import {AbsoluteFill, Easing} from 'remotion';
import type {TransitionPresentation, TransitionPresentationComponentProps} from '@remotion/transitions';

/**
 * Bộ chuyển cảnh mở rộng. Ý tưởng kỹ thuật (thời gian, đường cong, cách cảnh cũ/mới phối hợp) tham khảo
 * thư viện thẻ transition của video-shotcraft (Apache-2.0); toàn bộ mã viết lại, không dùng ảnh hay âm thanh của họ.
 *
 * Quy ước quan trọng: mỗi chuyển cảnh chỉ vẽ ĐÚNG MỘT bản của cảnh (cảnh cũ một lớp, cảnh mới một lớp).
 * Không nhân đôi cảnh để cắt dải/vỡ mảnh, vì cảnh chứa <Audio> giọng đọc, nhân đôi sẽ nhân đôi tiếng.
 * Vì vậy các kiểu "dải/mảnh" ở đây đều làm bằng mặt nạ (mask) hoặc clip-path trên cảnh mới.
 *
 * Lưu ý thứ tự lớp: cảnh mới luôn nằm TRÊN cảnh cũ, nên mọi kiểu "mở ra" đều là cảnh mới lộ dần.
 * Cảnh nào bị đè dưới lớp mới thì chỉ chuyển động/tối đi, không thể che lên cảnh mới.
 */

type NoProps = Record<string, never>;
type DirProps = {direction: 'from-left' | 'from-right'};
type VDirProps = {direction: 'up' | 'down'};
type Cmp<P extends Record<string, unknown>> = React.FC<TransitionPresentationComponentProps<P>>;

const noProps =
  (component: Cmp<NoProps>) =>
  (): TransitionPresentation<NoProps> => ({component, props: {} as NoProps});

const withProps =
  <P extends Record<string, unknown>>(component: Cmp<P>) =>
  (props: P): TransitionPresentation<P> => ({component, props});

const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
const IN_OUT = Easing.bezier(0.65, 0, 0.35, 1);
const SOFT = Easing.bezier(0.45, 0, 0.55, 1);
const HEAVY_OUT = Easing.bezier(0.12, 0.9, 0.2, 1); // quán tính nặng: vào nhanh, dừng chậm

// ============================== 3D ==============================

// ---------- cube: hai mặt khối lập phương, cảnh cũ quay đi, cảnh mới quay vào ----------

const CubeComponent: Cmp<DirProps> = ({children, presentationDirection, presentationProgress, passedProps}) => {
  const p = IN_OUT(presentationProgress);
  const sign = passedProps.direction === 'from-right' ? 1 : -1;
  const entering = presentationDirection === 'entering';
  // Hai mặt chung một cạnh: cạnh phải của mặt cũ trùng cạnh trái của mặt mới (khi vào từ phải)
  const x = entering ? (1 - p) * 100 * sign : -p * 100 * sign;
  const rot = entering ? (1 - p) * 90 * sign : -p * 90 * sign;
  const origin = entering === (sign === 1) ? 'left center' : 'right center';
  const shade = entering ? 0.45 + 0.55 * p : 1 - 0.5 * p;
  return (
    <AbsoluteFill
      style={{
        transformOrigin: origin,
        transform: `perspective(1800px) translateX(${x.toFixed(3)}%) rotateY(${rot.toFixed(3)}deg)`,
        filter: `brightness(${shade.toFixed(3)})`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
export const cube = withProps(CubeComponent);

// ---------- door: cảnh mới bản lề ở một mép, xoay mở ra như cánh cửa đè lên cảnh cũ ----------

const DoorComponent: Cmp<DirProps> = ({children, presentationDirection, presentationProgress, passedProps}) => {
  const p = IN_OUT(presentationProgress);
  const fromLeft = passedProps.direction === 'from-left';
  const entering = presentationDirection === 'entering';
  if (!entering) {
    return <AbsoluteFill style={{filter: `brightness(${(1 - 0.45 * p).toFixed(3)})`}}>{children}</AbsoluteFill>;
  }
  const rot = (1 - p) * 90 * (fromLeft ? 1 : -1);
  return (
    <AbsoluteFill
      style={{
        transformOrigin: fromLeft ? 'left center' : 'right center',
        transform: `perspective(2200px) rotateY(${rot.toFixed(3)}deg)`,
        filter: `brightness(${(0.5 + 0.5 * p).toFixed(3)})`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
export const door = withProps(DoorComponent);

// ============================== Đẩy / trượt ==============================

// ---------- lift: cảnh mới đẩy cả cảnh cũ lên (hoặc xuống), hai tấm cứng cùng tốc độ, có bóng ở mép tiếp xúc ----------

const LiftComponent: Cmp<VDirProps> = ({children, presentationDirection, presentationProgress, passedProps}) => {
  const p = HEAVY_OUT(presentationProgress);
  const s = passedProps.direction === 'up' ? 1 : -1;
  const entering = presentationDirection === 'entering';
  const y = entering ? (1 - p) * 100 * s : -p * 100 * s;
  return (
    <AbsoluteFill
      style={{
        transform: `translateY(${y.toFixed(3)}%)`,
        boxShadow: entering ? `0 ${-40 * s}px 60px rgba(0,0,0,0.4)` : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
export const lift = withProps(LiftComponent);

// ---------- cover: cảnh mới trượt đè lên, cảnh cũ lùi chậm và tối đi (thị sai kiểu iOS) ----------

const CoverComponent: Cmp<DirProps> = ({children, presentationDirection, presentationProgress, passedProps}) => {
  const p = IN_OUT(presentationProgress);
  const sign = passedProps.direction === 'from-right' ? 1 : -1;
  const entering = presentationDirection === 'entering';
  if (entering) {
    return (
      <AbsoluteFill
        style={{
          transform: `translateX(${((1 - p) * 100 * sign).toFixed(3)}%)`,
          boxShadow: `${-30 * sign}px 0 60px rgba(0,0,0,0.35)`,
        }}
      >
        {children}
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill
      style={{
        transform: `translateX(${(-p * 28 * sign).toFixed(3)}%)`,
        filter: `brightness(${(1 - 0.55 * p).toFixed(3)})`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
export const cover = withProps(CoverComponent);

// ============================== Xuyên / xoáy / mờ ==============================

// ---------- spin: xoáy nhẹ kèm phóng to, như bị hút vào xoáy rồi bung ra cảnh mới ----------
// Hệ số phóng đủ lớn để góc ảnh không lộ mép đen khi đang xoay (xoay tối đa 10 độ, phóng tối thiểu ~1.06 → 1.35)

const SpinComponent: Cmp<DirProps> = ({children, presentationDirection, presentationProgress, passedProps}) => {
  const p = IN_OUT(presentationProgress);
  const sign = passedProps.direction === 'from-right' ? 1 : -1;
  const entering = presentationDirection === 'entering';
  const rot = (entering ? -(1 - p) * 10 : p * 10) * sign;
  const scale = entering ? 1 + 0.35 * (1 - p) : 1 + 0.35 * p;
  const opacity = entering ? Math.min(1, p * 1.8) : 1;
  const blur = Math.sin(Math.PI * presentationProgress) * 10;
  return (
    <AbsoluteFill
      style={{
        opacity,
        transform: `rotate(${rot.toFixed(3)}deg) scale(${scale.toFixed(4)})`,
        filter: blur > 0.4 ? `blur(${blur.toFixed(2)}px)` : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
export const spin = withProps(SpinComponent);

// ---------- defocus: mất nét rồi nét lại, hòa vào nhau (hợp cảnh cảm xúc, nhẹ nhàng) ----------

const DefocusComponent: Cmp<NoProps> = ({children, presentationDirection, presentationProgress}) => {
  const p = SOFT(presentationProgress);
  const entering = presentationDirection === 'entering';
  const blur = (entering ? 1 - p : p) * 30;
  return (
    <AbsoluteFill
      style={{
        opacity: entering ? p : 1,
        transform: `scale(${(entering ? 1.06 - 0.06 * p : 1 + 0.06 * p).toFixed(4)})`,
        filter: blur > 0.4 ? `blur(${blur.toFixed(2)}px)` : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};
export const defocus = noProps(DefocusComponent);

// ============================== Mặt nạ hình học ==============================

// Cảnh mới lộ dần qua một hình; cảnh cũ nằm yên bên dưới. Ở khung cuối bỏ hẳn mặt nạ để không còn đường nứt.

const REVEAL_DONE = 0.995;

// ---------- slit: khe dọc ở giữa mở rộng sang hai bên (cửa đôi mở) ----------

const SlitComponent: Cmp<NoProps> = ({children, presentationDirection, presentationProgress}) => {
  if (presentationDirection !== 'entering') return <AbsoluteFill>{children}</AbsoluteFill>;
  const p = IN_OUT(presentationProgress);
  const side = ((1 - p) * 50).toFixed(3);
  return (
    <AbsoluteFill style={{clipPath: presentationProgress >= REVEAL_DONE ? undefined : `inset(0 ${side}% 0 ${side}%)`}}>
      <AbsoluteFill style={{transform: `scale(${(1.06 - 0.06 * p).toFixed(4)})`}}>{children}</AbsoluteFill>
    </AbsoluteFill>
  );
};
export const slit = noProps(SlitComponent);

// ---------- diamond: hình thoi nở từ tâm ----------

const DiamondComponent: Cmp<NoProps> = ({children, presentationDirection, presentationProgress}) => {
  if (presentationDirection !== 'entering') return <AbsoluteFill>{children}</AbsoluteFill>;
  const k = IN_OUT(presentationProgress);
  // Đỉnh cách tâm k × (cả chiều rộng/cao): k = 1 thì hình thoi phủ kín cả bốn góc, mọi khổ video
  const a = 50 - 100 * k;
  const b = 50 + 100 * k;
  const poly = `polygon(50% ${a.toFixed(2)}%, ${b.toFixed(2)}% 50%, 50% ${b.toFixed(2)}%, ${a.toFixed(2)}% 50%)`;
  return <AbsoluteFill style={{clipPath: presentationProgress >= REVEAL_DONE ? undefined : poly}}>{children}</AbsoluteFill>;
};
export const diamond = noProps(DiamondComponent);

// ---------- shutter: nhiều dải ngang, mỗi dải mở lệch nhịp thành một làn sóng ----------
// shutter: dải ngang, mở từ trái sang phải, dải trên mở trước. comb: dải dọc, mở từ trên xuống, dải trái mở trước.
// Số dải chọn sao cho chia hết các khổ video phổ biến (720/1080/1280/1920) để không hở khe giữa các dải.

const stripMask = (progress: number, n: number, stagger: number, vertical: boolean): React.CSSProperties => {
  const span = 1 - (n - 1) * stagger;
  const images: string[] = [];
  const sizes: string[] = [];
  const positions: string[] = [];
  for (let i = 0; i < n; i++) {
    const local = clamp01((progress - i * stagger) / span);
    const edge = (SOFT(local) * 100).toFixed(2);
    const at = ((i / (n - 1)) * 100).toFixed(3);
    if (vertical) {
      images.push(`linear-gradient(180deg, #000 ${edge}%, transparent ${edge}%)`);
      sizes.push(`${(100 / n).toFixed(4)}% 100%`);
      positions.push(`${at}% 0`);
    } else {
      images.push(`linear-gradient(90deg, #000 ${edge}%, transparent ${edge}%)`);
      sizes.push(`100% ${(100 / n).toFixed(4)}%`);
      positions.push(`0 ${at}%`);
    }
  }
  const image = images.join(',');
  const size = sizes.join(',');
  const position = positions.join(',');
  return {
    maskImage: image,
    WebkitMaskImage: image,
    maskSize: size,
    WebkitMaskSize: size,
    maskPosition: position,
    WebkitMaskPosition: position,
    maskRepeat: 'no-repeat',
    WebkitMaskRepeat: 'no-repeat',
  };
};

const makeStrips = (n: number, stagger: number, vertical: boolean): Cmp<NoProps> => ({
  children,
  presentationDirection,
  presentationProgress,
}) => {
  if (presentationDirection !== 'entering') return <AbsoluteFill>{children}</AbsoluteFill>;
  const style = presentationProgress >= REVEAL_DONE ? undefined : stripMask(presentationProgress, n, stagger, vertical);
  return <AbsoluteFill style={style}>{children}</AbsoluteFill>;
};

export const shutter = noProps(makeStrips(10, 0.06, false));
