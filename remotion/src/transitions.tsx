import React from 'react';
import {AbsoluteFill, Easing} from 'remotion';
import type {TransitionPresentation, TransitionPresentationComponentProps} from '@remotion/transitions';

/**
 * Hai kiểu chuyển cảnh tự viết thêm cho @remotion/transitions.
 * Ý tưởng kỹ thuật tham khảo từ video-shotcraft (Apache-2.0): "chớp trắng" và "đẩy nhanh có mờ chuyển động".
 * Chuyển cảnh chỉ chồng lên đoạn lặng cuối cảnh trước nên không ảnh hưởng giọng đọc.
 */

// ---------- flash: chớp trắng, đổi cảnh ngay lúc trắng nhất ----------

type FlashProps = Record<string, never>;

const FlashComponent: React.FC<TransitionPresentationComponentProps<FlashProps>> = ({
  children,
  presentationDirection,
  presentationProgress,
}) => {
  const p = presentationProgress;
  const entering = presentationDirection === 'entering';
  // Cảnh cũ giữ đến giữa chuyển cảnh, cảnh mới hiện từ giữa: đổi cảnh xảy ra đúng lúc màn hình trắng xóa
  const visible = entering ? p >= 0.5 : p < 0.5;
  const peak = Math.pow(1 - Math.abs(2 * p - 1), 1.5);
  return (
    <AbsoluteFill>
      <AbsoluteFill style={{opacity: visible ? 1 : 0}}>{children}</AbsoluteFill>
      {entering ? (
        <AbsoluteFill style={{backgroundColor: 'white', opacity: peak, pointerEvents: 'none'}} />
      ) : null}
    </AbsoluteFill>
  );
};

export const flash = (): TransitionPresentation<FlashProps> => ({
  component: FlashComponent,
  props: {} as FlashProps,
});

// ---------- push: đẩy ngang nhanh + mờ theo vận tốc ----------

type PushProps = {direction: 'from-left' | 'from-right'};

const PUSH_EASE = Easing.bezier(0.65, 0, 0.35, 1);
const PUSH_MAX_BLUR = 18; // px, đạt đỉnh ở giữa chuyển cảnh (lúc nhanh nhất)

const PushComponent: React.FC<TransitionPresentationComponentProps<PushProps>> = ({
  children,
  presentationDirection,
  presentationProgress,
  passedProps,
}) => {
  const p = PUSH_EASE(presentationProgress);
  const sign = passedProps.direction === 'from-left' ? -1 : 1;
  const entering = presentationDirection === 'entering';
  const x = entering ? (1 - p) * 100 * sign : -p * 100 * sign;
  const blur = Math.sin(Math.PI * presentationProgress) * PUSH_MAX_BLUR;
  return (
    <AbsoluteFill
      style={{
        transform: `translateX(${x}%)`,
        filter: blur > 0.4 ? `blur(${blur.toFixed(2)}px)` : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

export const push = (props: PushProps): TransitionPresentation<PushProps> => ({
  component: PushComponent,
  props,
});

// ---------- zoom: xuyên qua cảnh cũ, cảnh mới lao ra từ phía trước ----------

type ZoomProps = Record<string, never>;

const ZOOM_EASE = Easing.bezier(0.55, 0, 0.25, 1);

const ZoomComponent: React.FC<TransitionPresentationComponentProps<ZoomProps>> = ({
  children,
  presentationDirection,
  presentationProgress,
}) => {
  const p = ZOOM_EASE(presentationProgress);
  const entering = presentationDirection === 'entering';
  // Cảnh cũ phóng to dần (như máy quay lao vào), cảnh mới hiện rõ dần từ trạng thái hơi phóng to và mờ
  const scale = entering ? 1.22 - 0.22 * p : 1 + 0.35 * p;
  const opacity = entering ? Math.min(1, p * 1.6) : 1;
  const blur = Math.sin(Math.PI * presentationProgress) * 12;
  return (
    <AbsoluteFill
      style={{
        opacity,
        transform: `scale(${scale.toFixed(4)})`,
        filter: blur > 0.4 ? `blur(${blur.toFixed(2)}px)` : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

export const zoom = (): TransitionPresentation<ZoomProps> => ({
  component: ZoomComponent,
  props: {} as ZoomProps,
});

// ---------- iris: cảnh mới nở ra từ giữa màn hình thành hình tròn ----------

type IrisProps = Record<string, never>;

const IRIS_EASE = Easing.bezier(0.65, 0, 0.35, 1);
// Bán kính 100% của circle() tính theo căn((w²+h²)/2) nên cần ~71% mới phủ tới góc màn hình
const IRIS_FULL = 72;

const IrisComponent: React.FC<TransitionPresentationComponentProps<IrisProps>> = ({
  children,
  presentationDirection,
  presentationProgress,
}) => {
  const p = IRIS_EASE(presentationProgress);
  const entering = presentationDirection === 'entering';
  return (
    <AbsoluteFill
      style={{
        clipPath: entering ? `circle(${(p * IRIS_FULL).toFixed(2)}% at 50% 50%)` : undefined,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

export const iris = (): TransitionPresentation<IrisProps> => ({
  component: IrisComponent,
  props: {} as IrisProps,
});

// ---------- dip: tối dần về đen rồi sáng lên cảnh mới (hợp đoạn chuyển ý, nghiêm túc) ----------

type DipProps = Record<string, never>;

const DipComponent: React.FC<TransitionPresentationComponentProps<DipProps>> = ({
  children,
  presentationDirection,
  presentationProgress,
}) => {
  const p = presentationProgress;
  const entering = presentationDirection === 'entering';
  const opacity = entering ? Math.max(0, 2 * p - 1) : Math.max(0, 1 - 2 * p);
  return <AbsoluteFill style={{opacity}}>{children}</AbsoluteFill>;
};

export const dip = (): TransitionPresentation<DipProps> => ({
  component: DipComponent,
  props: {} as DipProps,
});
