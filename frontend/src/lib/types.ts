import type { SensorSnapshot as Sensors, PartStatus, ApiRuntimeState as RuntimeState, DemoRequest, ControlRequest, VisionSnapshot } from '../client/types.gen';
export type { Settings, SensorSnapshot as Sensors, SessionSummary, HardwareSnapshot, PartStatus, RuleStatus as Rule } from '../client/types.gen';

export type DataMode = RuntimeState['mode'];
export type VisionSource = RuntimeState['vision_source'];
export type VisionInput = NonNullable<RuntimeState['vision_input']>;
export type Posture = Sensors['posture'];
export type Scenario = DemoRequest['scenario'];
export type ControlAction = ControlRequest['action'];
export type ScoreComponent = 'noise' | 'temperature' | 'humidity' | 'posture';
export type OccupancyInput = Sensors['occupied'];

export type DeskEvent = Pick<import('../client/types.gen').EventRecord, 'id' | 'event_type' | 'timestamp' | 'severity' | 'message'> & Partial<import('../client/types.gen').EventRecord>;
// Older stored sessions can lack the longest-sitting aggregate.
export type StudySession = Omit<import('../client/types.gen').SessionRecord, 'longest_sitting_seconds'> &
  Partial<Pick<import('../client/types.gen').SessionRecord, 'longest_sitting_seconds'>>;

export type { ApiRuntimeState as DeskState, ApiChairSnapshot as ChairSnapshot, ScoreResult as StudyConditionScore, DeviceStatus as Device } from '../client/types.gen';

export type TrackerState = NonNullable<VisionSnapshot['trackerState']>;

export type PartStatusValue = PartStatus['status'];

type SampleFields = import('../client/types.gen').SamplePoint;
/** What the history charts read. The first group is required of every record; older records can lack the sensors in the second. */
export type HistoryChartPoint = Pick<SampleFields, 'timestamp' | 'mode' | 'occupied' | 'posture' | 'temperature_c'> &
  Partial<Pick<SampleFields, 'score' | 'score_coverage_percent' | 'humidity_percent' | 'noise_dbfs' | 'gyro_x' | 'gyro_y' | 'gyro_z' | 'fps'>>;
export type { SamplePoint as HistoryPoint, ObservedMetrics as Metrics } from '../client/types.gen';
export type { HistorySession } from './history-records';
