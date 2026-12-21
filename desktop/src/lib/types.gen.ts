/* 自动生成，勿手改 —— 源：core/schemas.py
 *
 * 重新生成：python tools/gen_types.py
 * 校验漂移：python tools/gen_types.py --check（门禁第 3 步会跑）
 *
 * 为什么要有这个文件：接口字段以前是前端手抄的，后端加个字段前端不知道、
 * 后端改个名字前端编译也不报错，等到上课才炸。现在字段只有一份定义。
 */


export type ApiError = {
  code: string;
  message: string;
  detail?: string | null;
};

export type ApiOk = {
  ok?: true;
  data: unknown;
};

export type ApiFail = {
  ok?: false;
  error: ApiError;
};

export type BankStats = {
  word?: number;
  excel?: number;
  ppt?: number;
  win?: number;
  net?: number;
  single?: number;
  judge?: number;
};

export type BankInfo = {
  loaded: boolean;
  status: string;
  name?: string;
  path?: string;
  total?: number;
  stats?: BankStats;
  load_ms?: number;
  message?: string;
};

export type DriveInfo = {
  mounted: boolean;
  letter?: string;
  path?: string;
};

export type HealthData = {
  app: string;
  api_version: string;
  kernel_version: string;
  mode: "student" | "teach" | "teacher";
  pid: number;
  started_at: string;
  bank: BankInfo;
  drive: DriveInfo;
  rules?: Record<string, unknown>;
  kernel_source?: string;
  update?: Record<string, unknown>;
};

export type QuestionBrief = {
  id: number;
  code: string;
  type: string;
  kind: string;
  title: string;
  pnt: number;
  is_choice: boolean;
  best?: number | null;
};

export type SubjectGroup = {
  key: string;
  name: string;
  count: number;
  questions: QuestionBrief[];
};

export type BankTree = {
  bank_name: string;
  total: number;
  groups: SubjectGroup[];
};

export type StepItem = {
  desc: string;
  pnt?: number;
  done?: boolean | null;
};

export type HintItem = {
  target: string;
  pnt?: number;
  path_hint: string;
};

export type QuestionDetail = {
  id: number;
  code: string;
  type: string;
  kind: string;
  title: string;
  stem: string;
  pnt: number;
  is_choice: boolean;
  qtype?: string;
  options?: string[][];
  steps?: StepItem[];
  hints?: HintItem[];
  asset_dir?: string | null;
  target?: string | null;
};

export type ProfileData = {
  klass?: string;
  student?: string;
  has_identity?: boolean;
  enabled?: boolean;
  teacher_status?: string;
  teacher_connected?: boolean;
  host?: string;
  port?: number;
};

export type ProfileBody = {
  klass?: string;
  student?: string;
  host?: string | null;
  port?: number | null;
  enabled?: boolean | null;
};

export type ProfileSave = {
  klass: string;
  student: string;
  changed?: boolean;
  cleared?: number;
  message?: string;
};

export type HelpBody = {
  on?: boolean;
  qid?: number | null;
  text?: string;
};

export type HelpStateData = {
  on?: boolean;
  ban?: boolean;
  status?: string;
  connected?: boolean;
  message?: string;
};

export type AboutData = {
  app: string;
  version: string;
  kernel_version: string;
  api_version: string;
  contact?: string;
  office?: string;
  disclaimer?: string;
  usage?: string;
  features?: string;
  thanks?: string;
  changes?: string;
  bank_name?: string;
  bank_total?: number;
  content_label?: string;
};

export type CallItem = {
  id: number;
  kind?: string;
  text?: string;
  qid?: string;
  ts?: number;
  acked?: boolean;
  done?: boolean;
};

export type CallList = {
  items?: CallItem[];
  closeSeq?: number;
  pending?: number;
};

export type CallAckBody = {
  id: number;
  done?: boolean;
};

export type CallAckResult = {
  id: number;
  done: boolean;
  sent?: boolean;
  queued?: boolean;
  message?: string;
};

export type VersionData = {
  api_version: string;
  kernel_version: string;
  student_version: string;
};

export type SessionActionBody = {
  action: string;
  klass?: string;
  label?: string;
  seats?: string;
  force?: boolean;
  mode?: string;
};

export type SessionStartBody = {
  action?: "start";
  klass?: string;
  label?: string;
  seats?: string;
  force?: boolean;
  mode?: string;
};

export type TeacherSessionData = {
  started_at?: number;
  klass?: string;
  label?: string;
  mixed?: boolean;
};

export type SessionConflictData = {
  assign?: boolean;
  groupMode?: boolean;
  groupRace?: boolean;
  deductions?: number;
  seen?: number;
  reports?: number;
  seenAll?: number;
  reportsAll?: number;
  messages?: string[];
  any?: boolean;
};

export type SeatParseData = {
  count?: number;
  max?: number;
};

export type RosterReadinessData = {
  count?: number;
  withSeat?: number;
  strict?: boolean;
};

export type SessionPreflightData = {
  klass?: string;
  seats?: SeatParseData;
  roster?: RosterReadinessData;
  conflicts?: SessionConflictData;
  session?: TeacherSessionData;
};

export type SessionStartResult = {
  on?: boolean;
  session?: TeacherSessionData;
  already?: boolean;
  message?: string;
};

export type ProfileCheckData = {
  allowed: boolean;
  status: string;
  message: string;
  klass?: string;
  student?: string;
  seatNo?: number | null;
  seatSource?: "roster" | "ip" | "";
};

export type TeacherStudentData = {
  klass?: string;
  student?: string;
  host?: string;
  ip?: string;
  seatNo?: number | null;
  seatSource?: "roster" | "ip" | "";
  lastSeen?: number;
  online?: boolean;
  count?: number;
  rate?: number;
  seconds?: number;
  lastQid?: number | null;
  lastScore?: number;
  lastTotal?: number;
  lastSeconds?: number;
  points?: number;
  assignDone?: number | null;
  assignFull?: number | null;
  assignAnswered?: number | null;
  assignTotal?: number | null;
  assignDeadline?: number;
  assignState?: "none" | "not_started" | "working" | "all_submitted" | "full" | "expired";
  roundDone?: boolean;
  answered?: number;
  goal?: number;
  level?: "zero" | "below" | "ok";
  signed?: boolean;
};

export type TeacherStudentsData = {
  items?: TeacherStudentData[];
  count?: number;
  assignTs?: number;
  roundDoneCount?: number;
  goal?: number;
  autoGoal?: boolean;
  assignCount?: number;
  unsignedSeats?: number[];
  seatMax?: number;
};

export type AssignSetBody = {
  ids?: number[];
  klass?: string;
  duration?: number | null;
};

export type AssignStateData = {
  ids?: number[];
  done?: number;
  total?: number;
  ts?: number;
  klass?: string;
  duration_sec?: number;
  deadline_ts?: number;
  auto_sec?: number;
  on_expire?: "none" | "lock" | "collect";
  server_now?: number;
};

export type AssignSetResult = {
  ids?: number[];
  klass?: string;
  message?: string;
  duration_sec?: number;
  deadline_ts?: number;
  auto_sec?: number;
  assign_ts?: number;
  server_now?: number;
};

export type GradeCheckData = {
  ok: boolean;
  op: string;
  label: string;
  expect: string;
  actual: string;
  note?: string;
  pnt: number;
  sub: number | null;
  group: number;
  subText: string;
};

export type GradeStepData = {
  desc: string;
  score: number;
  got: number;
  sub: number | null;
  subText: string;
  checks: GradeCheckData[];
};

export type ChoiceResultData = {
  selected?: string;
  answer?: string;
  selectedText?: string;
  answerText?: string;
  right?: boolean;
};

export type UnimplementedData = {
  op?: string;
  count?: number;
};

export type GradeResultData = {
  title?: string;
  text?: string;
  kind?: "egg" | "full" | "normal" | "";
};

export type GradeReportData = {
  qid?: number;
  subject?: string;
  total?: number;
  got?: number;
  percent?: number;
  error?: string;
  errorCode?: string;
  unimplemented?: UnimplementedData[];
  steps?: GradeStepData[];
  at?: number;
  choice?: ChoiceResultData | null;
  seconds?: number;
  timeText?: string;
  result?: GradeResultData | null;
};

export type SessionPreflightOk = {
  ok?: true;
  data: SessionPreflightData;
};

export type SessionStartOk = {
  ok?: true;
  data: SessionStartResult;
};

export type TeacherStudentsOk = {
  ok?: true;
  data: TeacherStudentsData;
};

export type AssignStateOk = {
  ok?: true;
  data: AssignStateData;
};

export type AssignSetOk = {
  ok?: true;
  data: AssignSetResult;
};

export type GradeReportOk = {
  ok?: true;
  data: GradeReportData;
};

export type TeacherDashboardData = {
  overview?: Record<string, unknown>;
  students?: Record<string, unknown>;
  calls?: Record<string, unknown>;
  net?: Record<string, unknown>;
  banHelp?: Record<string, unknown>;
  assign?: Record<string, unknown> | null;
  serverNow?: number;
};

export type TeacherDashboardOk = {
  ok?: true;
  data: TeacherDashboardData;
};

export type LayoutGroupData = {
  id?: string;
  members?: string[];
  manual?: boolean;
};

export type TeacherLayoutData = {
  view?: string;
  order?: string[];
  groupSize?: number;
  assignMode?: string;
  groups?: LayoutGroupData[];
  autoRace?: boolean;
};

export type ReviewRecordData = {
  klass?: string;
  student?: string;
  level?: string;
  text?: string;
  ts?: number;
};

export type ReviewListData = {
  items?: ReviewRecordData[];
};

export type RewardPayloadData = {
  kind?: string;
  title?: string;
  content?: string;
  scope?: string;
  scopeLabel?: string;
  amount?: number;
  petName?: string;
};

export type PetWalletData = {
  points?: number;
  shards?: number;
  eggs?: number;
  drawCount?: number;
  pityCount?: number;
  equippedPetId?: string;
  updatedAt?: number;
};

export type PetOwnedData = {
  petId?: string;
  name?: string;
  rarity?: string;
  level?: number;
  attrInt?: number;
  attrSta?: number;
  attrAgi?: number;
  attrCap?: number;
  source?: string;
  obtainedAt?: number;
};

export type PetCatalogItemData = {
  id?: string;
  name?: string;
  category?: string;
  rarity?: string;
};

export type PetCelebrationData = {
  id?: number;
  klass?: string;
  student?: string;
  seatNo?: number;
  petId?: string;
  petName?: string;
  rarity?: string;
  event?: string;
  text?: string;
  ts?: number;
  duration?: number;
};

export type PetStudentData = {
  wallet?: PetWalletData;
  owned?: PetOwnedData[];
  catalog?: PetCatalogItemData[];
  config?: Record<string, unknown>;
  celebrations?: PetCelebrationData[];
};

export type PetOpResult = {
  ok?: boolean;
  error?: string;
  need?: number;
  egg?: boolean;
  forced?: boolean;
  shards?: number;
  duplicate?: boolean;
  success?: boolean;
  petId?: string;
  name?: string;
  rarity?: string;
  celebrate?: PetCelebrationData | null;
  wallet?: PetWalletData | null;
};

