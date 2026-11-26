// Cấu trúc props.json do Python (src/remotion_render.py) ghi ra. Đổi ở đây thì đổi cả bên đó.

export type Caption = {
  text: string;
  /** Giây, tính từ đầu cảnh */
  start: number;
  end: number;
};

export type Background =
  | {type: 'image'; file: string}
  /** videoDuration: độ dài video gốc (giây), dùng để lặp lại cho đủ cảnh */
  | {type: 'video'; file: string; videoDuration: number};

export type SceneProps = {
  heading: string;
  /** File giọng đọc, đường dẫn tương đối trong public dir */
  audio: string;
  /** Độ dài cảnh (giây) = giọng đọc + khoảng lặng cuối */
  duration: number;
  /** Giọng đọc nói xong lúc nào (giây, từ đầu cảnh). Dùng để chia thời gian từng từ cho phụ đề karaoke */
  speech?: number;
  background: Background;
  captions: Caption[];
};

/**
 * fade/slide/wipe: có sẵn của Remotion | flash: chớp trắng rồi sang cảnh mới |
 * push: đẩy ngang nhanh kèm mờ chuyển động (kiểu "whip") | zoom: lao xuyên qua cảnh cũ |
 * iris: cảnh mới nở ra từ giữa thành hình tròn | blinds: mở qua 8 dải dọc như rèm cuốn |
 * dip: tối về đen rồi sáng lên cảnh mới |
 * cube/door: 3D | lift/cover: đẩy, đè | spin/defocus: xoáy, mất nét |
 * slit/diamond/shutter: mở theo hình |
 * mix: xoay vòng nhiều kiểu êm mắt, mỗi chỗ nối một kiểu
 */
export type TransitionType =
  | 'none'
  | 'fade'
  | 'slide'
  | 'wipe'
  | 'flash'
  | 'push'
  | 'zoom'
  | 'iris'
  | 'dip'
  | 'cube'
  | 'door'
  | 'lift'
  | 'cover'
  | 'spin'
  | 'defocus'
  | 'slit'
  | 'diamond'
  | 'shutter'
  | 'mix';

/**
 * zoom: chỉ zoom chậm như bản đầu | auto: xen kẽ push-in, pan, pull-out | mix: xoay vòng 10 kiểu êm mắt |
 * punch: crash zoom đàn hồi | tilt: ngẩng lên bật thẳng | glide: trang ảnh trượt ở góc xiên |
 * pullback: lùi xa dần từ cận cảnh | handheld: cầm tay | rack: kéo nét | orbit: quay vòng 3D
 */
export type CameraMode =
  | 'zoom'
  | 'auto'
  | 'mix'
  | 'punch'
  | 'tilt'
  | 'glide'
  | 'pullback'
  | 'handheld'
  | 'rack'
  | 'orbit';

/**
 * fade: hiện mờ dần cả câu | pop: cả câu bật ra có độ nảy |
 * karaoke: từng từ sáng vàng theo giọng đọc | words: từng từ hiện dần theo giọng đọc |
 * blur: từng từ nổi lên từ vùng mờ (vừa trượt lên vừa rõ dần), nhẹ nhàng, hợp video nghiêm túc |
 * rise: từng từ trồi lên từ một đường cắt, có nảy nhẹ | fill: màu quét từ trái sang phải trong từng từ đúng nhịp đọc |
 * type: gõ từng chữ có con trỏ | marker: từ khóa được bút dạ quang quét dưới
 */
export type CaptionStyle =
  | 'fade'
  | 'pop'
  | 'karaoke'
  | 'words'
  | 'blur'
  | 'rise'
  | 'fill'
  | 'type'
  | 'marker';

export type VideoProps = {
  width: number;
  height: number;
  fps: number;
  /** Chuyển cảnh chồng lên đoạn lặng cuối cảnh trước, nên tổng độ dài ngắn đi (số cảnh - 1) x seconds */
  transition: {type: TransitionType; seconds: number; /** Số khung hình do Python tính sẵn */ frames?: number};
  /** Không có (props.json cũ) thì dùng 'fade' */
  captionStyle?: CaptionStyle;
  /** Không có (props.json cũ) thì dùng 'zoom' như trước */
  camera?: CameraMode;
  /** Phủ thêm vignette + hạt phim cho ra chất điện ảnh. Không có (props.json cũ) thì tắt */
  polish?: boolean;
  /** Thêm vệt sáng ấm (light leak) quét qua đầu mỗi cảnh. Chỉ có tác dụng khi polish bật */
  lightLeak?: boolean;
  scenes: SceneProps[];
};

export const defaultProps: VideoProps = {
  width: 1920,
  height: 1080,
  fps: 30,
  transition: {type: 'fade', seconds: 0.3},
  captionStyle: 'fade',
  camera: 'zoom',
  polish: false,
  lightLeak: false,
  scenes: [],
};
