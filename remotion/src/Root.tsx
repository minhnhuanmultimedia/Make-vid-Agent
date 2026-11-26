import React from 'react';
import {Composition, CalculateMetadataFunction} from 'remotion';
import {Main} from './Main';
import {totalFrames} from './timing';
import {VideoProps, defaultProps} from './types';

// Kích thước, fps và tổng độ dài lấy hết từ props.json, nên đổi tỉ lệ khung hình không cần sửa code
const calculateMetadata: CalculateMetadataFunction<VideoProps> = ({props}) => {
  return {
    // Studio mở với props rỗng vẫn cần ít nhất 1 khung hình (totalFrames đã lo)
    durationInFrames: totalFrames(props),
    fps: props.fps,
    width: props.width,
    height: props.height,
  };
};

export const RemotionRoot: React.FC = () => (
  <Composition
    id="Main"
    component={Main}
    durationInFrames={30}
    fps={defaultProps.fps}
    width={defaultProps.width}
    height={defaultProps.height}
    defaultProps={defaultProps}
    calculateMetadata={calculateMetadata}
  />
);
