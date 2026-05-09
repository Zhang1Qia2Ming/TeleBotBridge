import { useCameraSocket } from '../../hooks/useCameraSocket';
import { getWsUrl } from '../../backendUrls';

function VideoFeed({ url, label, className }) {
  const { imageUrl, status } = useCameraSocket(url);

  return (
    <div className={`video-feed ${className || ''}`}>
      {imageUrl ? (
        <img src={imageUrl} alt={label} className="video-img" />
      ) : (
        <div className="video-placeholder">
          <span className="video-placeholder-label">{label}</span>
          <span className="video-placeholder-status">
            {status === 'connecting' ? '连接中…' : '未连接'}
          </span>
        </div>
      )}
      <div className="video-label">{label}</div>
    </div>
  );
}

export function VideoPanel() {
  return (
    <div className="video-panel">
      <VideoFeed
        url={getWsUrl('/ws/camera/color')}
        label="彩色相机"
        className="video-feed-main"
      />
      <div className="video-row">
        <VideoFeed
          url={getWsUrl('/ws/camera/fisheye0')}
          label="鱼眼 0"
          className="video-feed-small"
        />
        <VideoFeed
          url={getWsUrl('/ws/camera/fisheye1')}
          label="鱼眼 1"
          className="video-feed-small"
        />
      </div>
    </div>
  );
}
