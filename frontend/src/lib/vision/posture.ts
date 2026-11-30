/** Display types generated from the Python posture API. */
import type { VisionSnapshot, SensorSnapshot } from '../../client/types.gen';
export type CameraView = VisionSnapshot['view'];
export type PostureLabel = SensorSnapshot['posture'];
export type { ApiPoseGeometry as PoseGeometry, ApiHeadBow as HeadBowGeometry,
  ApiUpperBody as UpperBodyGeometry, ApiCalibrationStatus as CalibrationState,
  ApiPostureResult as PostureResult } from '../../client/types.gen';
