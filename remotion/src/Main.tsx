import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  Loop,
  OffthreadVideo,
  Series,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {TransitionSeries, linearTiming, TransitionPresentation} from '@remotion/transitions';
import {fade} from '@remotion/transitions/fade';
import {slide} from '@remotion/transitions/slide';
import {wipe} from '@remotion/transitions/wipe';
import {sceneFrames, toFrames, transitionFrames} from './timing';
import {Captions} from './Captions';
import {cameraPose} from './camera';
import {Polish} from './Polish';
import {dip, flash, iris, push, zoom} from './transitions';
import {
  cover,
  cube,
  defocus,
  diamond,
  door,
  lift,
  shutter,
  slit,
  spin,
} from './transitionsExtra';
import {Background, CameraMode, CaptionStyle, SceneProps, TransitionType, VideoProps} from './types';

const Backdrop: React.FC<{
  background: Background;
  index: number;
  frames: number;
  camera: CameraMode;
}> = ({background, index, frames, camera}) => {
  const frame = useCurrentFrame();
  const {fps, width} = useVideoConfig();

  if (background.type === 'video') {
    // Video của bạn: lặp cho đủ cảnh, bỏ tiếng gốc (giọng đọc đã có Audio riêng)
    const loopFrames = toFrames(background.videoDuration, fps);
    return (
      <Loop durationInFrames={loopFrames}>
        <OffthreadVideo
          src={staticFile(background.file)}
          muted
          style={{width: '100%', height: '100%', objectFit: 'cover'}}
        />
      </Loop>
    );
  }

  const pose = cameraPose(camera, {frame, frames, fps, width, index});
  return (
    <Img
      src={staticFile(background.file)}
      style={{
        width: '100%',
        height: '100%',
        objectFit: 'cover',
        transform: pose.transform,
        transformOrigin: pose.transformOrigin,
        filter: pose.filter,
      }}
    />
  );
};

const Scene: React.FC<{
  scene: SceneProps;
  index: number;
  frames: number;
  captionStyle: CaptionStyle;
  camera: CameraMode;
  polish: boolean;
  lightLeak: boolean;
}> = ({scene, index, frames, captionStyle, camera, polish, lightLeak}) => (
  <AbsoluteFill style={{backgroundColor: 'black', overflow: 'hidden'}}>
    <Backdrop background={scene.background} index={index} frames={frames} camera={camera} />
    {polish ? <Polish lightLeak={lightLeak} /> : null}
    <Captions captions={scene.captions} style={captionStyle} speechEnd={scene.speech} />
    <Audio src={staticFile(scene.audio)} />
  </AbsoluteFill>
);

// 'mix': mỗi chỗ nối một kiểu, lần lượt theo danh sách. Chỉ gồm các kiểu êm mắt; chớp trắng,
// xoáy và cửa đã loại vì dễ gây giật khi lặp nhiều lần trong một video.
const MIX_POOL: TransitionType[] = [
  'push',
  'zoom',
  'cover',
  'iris',
  'defocus',
  'lift',
  'cube',
  'diamond',
  'shutter',
  'slit',
  'fade',
];

// Kiểu chuyển cảnh: các kiểu có hướng đổi hướng xen kẽ cho đỡ đơn điệu
const presentationFor = (type: TransitionType, index: number): TransitionPresentation<any> => {
  const fromRight = index % 2 === 0;
  switch (type) {
    case 'slide':
      return slide({direction: fromRight ? 'from-right' : 'from-left'});
    case 'wipe':
      return wipe({direction: fromRight ? 'from-left' : 'from-right'});
    case 'flash':
      return flash();
    case 'push':
      return push({direction: fromRight ? 'from-right' : 'from-left'});
    case 'zoom':
      return zoom();
    case 'iris':
      return iris();
    case 'dip':
      return dip();
    case 'cube':
      return cube({direction: fromRight ? 'from-right' : 'from-left'});
    case 'door':
      return door({direction: fromRight ? 'from-right' : 'from-left'});
    case 'lift':
      return lift({direction: 'up'});
    case 'cover':
      return cover({direction: fromRight ? 'from-right' : 'from-left'});
    case 'spin':
      return spin({direction: fromRight ? 'from-right' : 'from-left'});
    case 'defocus':
      return defocus();
    case 'slit':
      return slit();
    case 'diamond':
      return diamond();
    case 'shutter':
      return shutter();
    case 'mix':
      return presentationFor(MIX_POOL[index % MIX_POOL.length], index);
    default:
      return fade();
  }
};

export const Main: React.FC<VideoProps> = (props) => {
  const frames = sceneFrames(props);
  const tFrames = transitionFrames(props);
  if (props.scenes.length === 0) {
    return <AbsoluteFill style={{backgroundColor: 'black'}} />;
  }

  const scenes = props.scenes.map((scene, i) => (
    <Scene
      key={`scene-${i}`}
      scene={scene}
      index={i}
      frames={frames[i]}
      captionStyle={props.captionStyle ?? 'fade'}
      camera={props.camera ?? 'zoom'}
      polish={props.polish ?? false}
      lightLeak={props.lightLeak ?? false}
    />
  ));

  if (tFrames === 0) {
    return (
      <AbsoluteFill style={{backgroundColor: 'black'}}>
        <Series>
          {scenes.map((scene, i) => (
            <Series.Sequence key={i} durationInFrames={frames[i]}>
              {scene}
            </Series.Sequence>
          ))}
        </Series>
      </AbsoluteFill>
    );
  }

  // Chuyển cảnh chồng lên đoạn lặng cuối cảnh trước (Python giữ tối đa 0,5 giây lặng),
  // nên giọng đọc của hai cảnh không bao giờ đè lên nhau.
  const elements: React.ReactElement[] = [];
  scenes.forEach((scene, i) => {
    elements.push(
      <TransitionSeries.Sequence key={`seq-${i}`} durationInFrames={frames[i]}>
        {scene}
      </TransitionSeries.Sequence>,
    );
    if (i < scenes.length - 1) {
      elements.push(
        <TransitionSeries.Transition
          key={`tr-${i}`}
          presentation={presentationFor(props.transition.type, i)}
          timing={linearTiming({durationInFrames: tFrames})}
        />,
      );
    }
  });

  return (
    <AbsoluteFill style={{backgroundColor: 'black', overflow: 'hidden'}}>
      <TransitionSeries>{elements}</TransitionSeries>
    </AbsoluteFill>
  );
};
