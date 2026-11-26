import {VideoProps} from './types';

export const toFrames = (seconds: number, fps: number) => Math.max(1, Math.round(seconds * fps));

export const sceneFrames = (props: VideoProps) =>
  props.scenes.map((s) => toFrames(s.duration, props.fps));

/**
 * Số khung hình của mỗi lần chuyển cảnh. Python (transition_frames() trong src/remotion_render.py) tính sẵn
 * và ghi vào props.json, để video và file .srt chắc chắn khớp nhau. Công thức dưới đây chỉ dùng khi
 * props.json không có trường `frames` (file cũ, hoặc Studio mở với props mặc định).
 */
export const transitionFrames = (props: VideoProps) => {
  if (props.transition.type === 'none' || props.scenes.length < 2) {
    return 0;
  }
  if (typeof props.transition.frames === 'number') {
    return Math.max(0, Math.round(props.transition.frames));
  }
  const shortest = Math.min(...sceneFrames(props));
  // Không để chuyển cảnh dài hơn nửa cảnh ngắn nhất
  return Math.min(toFrames(props.transition.seconds, props.fps), Math.floor(shortest / 2));
};

export const totalFrames = (props: VideoProps) => {
  const frames = sceneFrames(props);
  const sum = frames.reduce((a, b) => a + b, 0);
  return Math.max(1, sum - transitionFrames(props) * Math.max(0, frames.length - 1));
};
