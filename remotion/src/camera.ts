import {Easing} from 'remotion';
import type {CameraMode} from './types';

/**
 * Chuyển động máy quay cho ảnh nền tĩnh (video nền của người dùng giữ nguyên, không áp dụng).
 * Ý tưởng kỹ thuật tham khảo thư viện thẻ camera của video-shotcraft (Apache-2.0), viết lại cho ảnh stock:
 * crash-zoom-punch, overhead tilt-reveal, steep-tilt-glide, pull-back, bullet-time orbit.
 *
 * Mọi chuyển động là hàm thuần của (số khung hình, số khung của cảnh, chỉ số cảnh) nên dựng lại luôn ra cùng kết quả,
 * kể cả khi Remotion render song song nhiều luồng.
 *
 * Quy tắc an toàn: ảnh luôn được phóng sẵn đủ lớn để không bao giờ lộ mép đen. Với mỗi kiểu 3D (nghiêng, xoay)
 * hệ số phóng đã tính theo độ co của cạnh xa do phối cảnh; đừng giảm hệ số phóng mà không tính lại.
 */

export type CameraMove =
  | 'push'
  | 'pull'
  | 'pan-right'
  | 'pan-left'
  | 'punch'
  | 'tilt'
  | 'glide'
  | 'pullback'
  | 'handheld'
  | 'rack'
  | 'orbit';

export type CameraPose = {transform: string; transformOrigin?: string; filter?: string};
export type CameraContext = {frame: number; frames: number; fps: number; width: number; index: number};

const KEN_BURNS_ZOOM = 0.08;
const CAMERA_EASE = Easing.bezier(0.65, 0, 0.35, 1); // in-out đối xứng: máy khởi động và dừng mượt
const PAN_ZOOM = 1.12; // pan cần phóng sẵn để có chỗ trượt mà không lộ mép ảnh
const PAN_RANGE = 3; // % chiều rộng, nhỏ hơn nửa phần dư (6%) nên không lộ mép
const OUT_CUBIC = Easing.out(Easing.cubic);
const IN_CUBIC = Easing.in(Easing.cubic);

/** 'auto' giữ đúng như bản trước để video cũ dựng lại không đổi. */
export const AUTO_CYCLE: CameraMove[] = ['push', 'pan-right', 'pull', 'pan-left'];
/** 'mix' xoay vòng 10 kiểu êm mắt. */
export const MIX_CYCLE: CameraMove[] = [
  'push',
  'tilt',
  'pan-right',
  'handheld',
  'pullback',
  'glide',
  'pull',
  'punch',
  'pan-left',
  'orbit',
  'rack',
];

const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
const f3 = (x: number) => x.toFixed(3);

type Key = [frame: number, value: number, ease?: (t: number) => number];

/** Nội suy theo các mốc khung hình, mỗi đoạn có đường cong riêng (đường cong của đoạn nằm ở mốc cuối đoạn). */
const keyframes = (frame: number, keys: Key[]): number => {
  if (frame <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i++) {
    const [f1, v1, ease] = keys[i];
    const [f0, v0] = keys[i - 1];
    if (frame <= f1) {
      const t = f1 === f0 ? 1 : (frame - f0) / (f1 - f0);
      return v0 + (v1 - v0) * (ease ? ease(t) : t);
    }
  }
  return keys[keys.length - 1][1];
};

const PUNCH_ORIGINS = ['50% 50%', '36% 46%', '64% 46%', '50% 62%']; // mỗi cảnh lao vào một điểm khác nhau

/**
 * "Crash zoom": đứng yên một nhịp, hơi lùi lấy đà, rồi lao vào ~0,2 giây, lao quá đà rồi hồi lại 4% (đàn hồi).
 */
const crashZoom = (ctx: CameraContext): CameraPose => {
  const {frame, frames, fps, index} = ctx;
  const rush = Math.max(2, Math.round(0.2 * fps));
  const prep = Math.max(2, Math.round(0.2 * fps));
  const settle = Math.max(2, Math.round(0.17 * fps));
  // Nếu cảnh quá ngắn thì dồn lệnh lao vào sớm hơn để vẫn kịp chạy hết
  const hold = Math.max(0, Math.min(Math.round(0.45 * fps), frames - rush - settle - 2));
  const BASE = 1.04;
  const PEAK = 1.34;
  const LAND = 1.29;
  const keys: Key[] = [
    [0, BASE],
    [Math.max(0, hold - prep), BASE + 0.006],
    [hold, BASE - 0.02, OUT_CUBIC], // lùi lấy đà (vẫn >1 nên không lộ mép)
    [hold + rush, PEAK, IN_CUBIC], // lao vào: tăng tốc gấp
  ];
  keys.push([hold + rush + settle, LAND, OUT_CUBIC]);
  keys.push([Math.max(hold + rush + settle + 1, frames), LAND + 0.025]);
  const scale = keyframes(frame, keys);

  const into = frame - hold;
  const blur = into > 0 && into < rush ? Math.sin((Math.PI * into) / rush) * 6 : 0;
  return {
    transformOrigin: PUNCH_ORIGINS[index % PUNCH_ORIGINS.length],
    transform: `scale(${scale.toFixed(4)})`,
    filter: blur > 0.3 ? `blur(${blur.toFixed(2)}px)` : undefined,
  };
};

export const cameraPose = (mode: CameraMode, ctx: CameraContext): CameraPose => {
  const {frame, frames, fps, index} = ctx;
  const p = clamp01(frames > 0 ? frame / frames : 0);
  const t = frame / fps;
  const sign = index % 2 === 0 ? 1 : -1; // đổi hướng xen kẽ giữa các cảnh

  if (mode === 'zoom') {
    // Bản cũ: Ken Burns chậm, cảnh chẵn zoom vào, cảnh lẻ zoom ra
    const zoomIn = index % 2 === 0;
    return {transform: `scale(${f3(1 + KEN_BURNS_ZOOM * (zoomIn ? p : 1 - p))})`};
  }

  const move: CameraMove =
    mode === 'auto'
      ? AUTO_CYCLE[index % AUTO_CYCLE.length]
      : mode === 'mix'
        ? MIX_CYCLE[index % MIX_CYCLE.length]
        : mode;

  switch (move) {
    case 'push': {
      return {transform: `scale(${f3(1 + KEN_BURNS_ZOOM * CAMERA_EASE(p))})`};
    }
    case 'pull': {
      return {transform: `scale(${f3(1 + KEN_BURNS_ZOOM * (1 - CAMERA_EASE(p)))})`};
    }
    case 'pan-right':
    case 'pan-left': {
      const dir = move === 'pan-right' ? 1 : -1;
      const x = (CAMERA_EASE(p) - 0.5) * 2 * PAN_RANGE * dir;
      return {transform: `translateX(${f3(x)}%) scale(${PAN_ZOOM})`};
    }
    case 'punch':
      return crashZoom(ctx);

    case 'tilt': {
      // Ngẩng lên: ảnh nghiêng về phía sau (mép trên xa) rồi bật thẳng, bản lề ở mép dưới.
      // Ở 12° cạnh trên co còn ~0.89 và tụt xuống ~13% chiều cao nên cần phóng ≥1.15; công thức dưới cho 1.24.
      const e = OUT_CUBIC(clamp01(p / 0.45));
      const deg = 12 * (1 - e);
      const scale = 1.04 + 0.2 * (1 - e) + 0.02 * p;
      return {
        transformOrigin: '50% 100%',
        transform: `perspective(1200px) rotateX(${f3(deg)}deg) scale(${f3(scale)})`,
      };
    }
    case 'glide': {
      // Máy đứng yên, "trang ảnh" tự trượt ngang ở góc xiên 12° (cạnh xa co ~0.89 nên phóng 1.3 là đủ phủ).
      // Đường cong có độ dốc cuối khác 0 nên trượt không bị "khựng" ở cuối.
      const e = Easing.bezier(0.3, 0.12, 0.72, 0.9)(p);
      const x = (1 - 2 * e) * 2.5 * sign;
      return {
        transform: `perspective(1100px) rotateY(${f3(-12 * sign)}deg) scale(1.3) translateX(${f3(x)}%)`,
      };
    }
    case 'pullback': {
      // Lùi xa dần từ cận cảnh, nhanh lúc đầu rồi chậm hẳn: cảm giác "nhìn ra toàn cảnh"
      const e = OUT_CUBIC(p);
      return {transform: `scale(${f3(1 + 0.28 * (1 - e))})`};
    }
    case 'handheld': {
      // Cầm tay: tổng ba sóng sin tần số lệch nhau (không lặp lại cảm giác máy móc), biên độ <1,1% và <0,4°
      const ph = index * 1.7;
      const wob = (a: number, b: number, c: number) =>
        0.55 * Math.sin(a * t + ph) + 0.3 * Math.sin(b * t + ph * 1.9 + 1) + 0.15 * Math.sin(c * t + ph * 0.6 + 2);
      const x = 1.1 * wob(0.8, 2.1, 4.7);
      const y = 0.9 * wob(0.6, 1.7, 3.9);
      const rot = 0.35 * wob(0.5, 1.3, 3.1);
      return {transform: `translate(${f3(x)}%, ${f3(y)}%) rotate(${f3(rot)}deg) scale(1.06)`};
    }
    case 'rack': {
      // Kéo nét: đầu cảnh mờ rồi nét dần trong ~0,7 giây, đồng thời hơi lùi
      const e = OUT_CUBIC(clamp01(t / 0.7));
      const blur = 14 * (1 - e);
      const scale = 1.03 + 0.07 * (1 - e) + 0.02 * p;
      return {
        transform: `scale(${f3(scale)})`,
        filter: blur > 0.3 ? `blur(${blur.toFixed(2)}px)` : undefined,
      };
    }
    case 'orbit': {
      // Quay vòng quanh chủ thể ±8° (xấp xỉ bullet-time bằng một mặt phẳng), nhích ngang ngược chiều
      const e = CAMERA_EASE(p);
      return {
        transform: `perspective(1400px) rotateY(${f3((e - 0.5) * 16 * sign)}deg) translateX(${f3((e - 0.5) * -3 * sign)}%) scale(1.22)`,
      };
    }
  }
};
