import { useNavigationSocket } from '../../hooks/useNavigationSocket';
import { getWsUrl } from '../../backendUrls';
import { VideoPanel } from './VideoPanel';
import { NavigationPanel } from './NavigationPanel';
import { JoystickPanel } from './JoystickPanel';

export function NavigationModule({ sendCommand, robotStatus }) {
  const { robotPose, mapImageUrl, mapInfo, navPath, send } = useNavigationSocket(getWsUrl('/ws/navigation'));

  return (
    <div className="navigation-module">
      <div className="navigation-video-section">
        <VideoPanel />
      </div>
      <div className="navigation-map-section">
        <NavigationPanel mapImageUrl={mapImageUrl} robotPose={robotPose} mapInfo={mapInfo} navPath={navPath} send={send} />
        <JoystickPanel sendCommand={sendCommand} disabled={robotStatus !== 'connected'} />
      </div>
    </div>
  );
}
