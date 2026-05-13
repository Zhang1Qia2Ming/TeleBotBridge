import { useRobotSocket } from '../../hooks/useRobotSocket';
import { useNavigationSocket } from '../../hooks/useNavigationSocket';
import { getWsUrl } from '../../backendUrls';
import { VideoPanel } from './VideoPanel';
import { NavigationPanel } from './NavigationPanel';
import { JoystickPanel } from './JoystickPanel';

export function NavigationModule() {
  const { robotPose, mapImageUrl, mapInfo } = useNavigationSocket(getWsUrl('/ws/navigation'));
  const { status: robotStatus, sendCommand } = useRobotSocket(getWsUrl('/ws/robot'));

  return (
    <div className="navigation-module">
      <div className="navigation-video-section">
        <VideoPanel />
      </div>
      <div className="navigation-map-section">
        <NavigationPanel mapImageUrl={mapImageUrl} robotPose={robotPose} mapInfo={mapInfo} />
        <JoystickPanel sendCommand={sendCommand} disabled={robotStatus !== 'connected'} />
      </div>
    </div>
  );
}
