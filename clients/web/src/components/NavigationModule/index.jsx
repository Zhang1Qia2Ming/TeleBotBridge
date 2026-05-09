import { useNavigationSocket } from '../../hooks/useNavigationSocket';
import { getWsUrl } from '../../backendUrls';
import { VideoPanel } from './VideoPanel';
import { NavigationPanel } from './NavigationPanel';

export function NavigationModule() {
  const { robotPose, mapImageUrl } = useNavigationSocket(getWsUrl('/ws/navigation'));

  return (
    <div className="navigation-module">
      <div className="navigation-video-section">
        <VideoPanel />
      </div>
      <div className="navigation-map-section">
        <NavigationPanel mapImageUrl={mapImageUrl} robotPose={robotPose} />
      </div>
    </div>
  );
}
