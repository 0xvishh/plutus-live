import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react";
import {
  Activity01Icon,
  Alert01Icon,
  AppleStocksIcon,
  ArrowDown02Icon,
  ArrowLeft01Icon,
  ArrowLeftDoubleIcon,
  ArrowLeftRightIcon,
  ArrowRight02Icon,
  ArrowRightDoubleIcon,
  ArrowUpRight01Icon,
  ArrowUp02Icon,
  AttachmentIcon,
  Add01Icon,
  AnalyticsUpIcon,
  BanIcon,
  BarChartIcon,
  BotIcon,
  BracesIcon,
  Building03Icon,
  Calendar03Icon,
  Cancel01Icon,
  CancelCircleIcon,
  ChartCandlestickIcon,
  ChartLineData01Icon,
  CheckListIcon,
  CheckmarkCircle01Icon,
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  CircleCheckIcon,
  CircleDotIcon,
  CircleIcon,
  CircleSlashIcon,
  CircleXIcon,
  Clock01Icon,
  Clock03Icon,
  CodeIcon,
  Copy01Icon,
  CpuIcon,
  DashboardSpeed01Icon,
  DashboardSquare01Icon,
  DatabaseIcon,
  Delete02Icon,
  Download01Icon,
  ElectricPlugsIcon,
  ExternalLinkIcon,
  File02Icon,
  FileCheckIcon,
  FingerPrintIcon,
  FloppyDiskIcon,
  GemIcon,
  HorseIcon,
  GitCompareIcon,
  Globe02Icon,
  GlobeIcon,
  Grid02Icon,
  HelpCircleIcon,
  Image01Icon,
  Key02Icon,
  LanguageCircleIcon,
  Layers01Icon,
  LayoutLeftIcon,
  LibraryIcon,
  MoreHorizontalIcon,
  ListViewIcon,
  Menu02Icon,
  LoaderCircleIcon,
  MailSend01Icon,
  Message01Icon,
  MessageAdd01Icon,
  MessageSquareMoreIcon,
  MessageSquareTextIcon,
  MoonIcon,
  Notebook01Icon,
  OctagonIcon,
  OctagonXIcon,
  PencilIcon,
  PencilLineIcon,
  PiggyBankIcon,
  PlayIcon,
  PowerIcon,
  RefreshIcon,
  RotateLeft01Icon,
  Search01Icon,
  Search02Icon,
  SearchCheckIcon,
  SecurityCheckIcon,
  ServerStack01Icon,
  Settings01Icon,
  Shield01Icon,
  Shield02Icon,
  SigmaIcon,
  SlidersHorizontalIcon,
  SparklesIcon,
  SquareIcon,
  SquarePenIcon,
  SquareTerminalIcon,
  Sun01Icon,
  Target01Icon,
  TestTubeIcon,
  Tick01Icon,
  TimeScheduleIcon,
  UserCircle02Icon,
  UserMultipleIcon,
  Wallet01Icon,
  Wifi01Icon,
  WifiOff01Icon,
  Wrench01Icon,
  FlashIcon,
} from "@hugeicons/core-free-icons";

type IconProps = { className?: string };

/**
 * Icons are decorative here: every one sits beside a text label or inside a
 * control that carries its own accessible name, so they are hidden from the
 * a11y tree rather than announced twice.
 */
function makeIcon(icon: IconSvgElement) {
  return function Icon({ className = "h-4 w-4" }: IconProps) {
    return (
      <HugeiconsIcon
        icon={icon}
        className={className}
        strokeWidth={1.8}
        aria-hidden="true"
      />
    );
  };
}

// One export per name the codebase used from lucide-react (verified against
// the installed @hugeicons/core-free-icons exports — see
// .superpowers/sdd/task-2-report.md for the full mapping and every
// substitution made where the proposed/lucide-compat name didn't carry the
// right meaning).
export const Activity = makeIcon(Activity01Icon);
export const AlertTriangle = makeIcon(Alert01Icon);
export const ArrowDown = makeIcon(ArrowDown02Icon);
export const ArrowLeft = makeIcon(ArrowLeft01Icon);
export const ArrowLeftRight = makeIcon(ArrowLeftRightIcon);
export const ArrowRight = makeIcon(ArrowRight02Icon);
// Composer send button — same 02-family stroke as ArrowDown/ArrowRight.
export const ArrowUp = makeIcon(ArrowUp02Icon);
// Diagonal "opens elsewhere" arrow. Distinct from ArrowRight on purpose:
// right means next/forward within a view, up-right means this leaves it.
export const ArrowUpRight = makeIcon(ArrowUpRight01Icon);
export const Ban = makeIcon(BanIcon);
export const BarChart3 = makeIcon(BarChartIcon);
export const Bot = makeIcon(BotIcon);
// Curly braces — a raw/JSON request payload, distinct from Code2.
export const Braces = makeIcon(BracesIcon);
export const CalendarClock = makeIcon(TimeScheduleIcon);
export const CalendarRange = makeIcon(Calendar03Icon);
export const CandlestickChart = makeIcon(ChartCandlestickIcon);
export const Check = makeIcon(Tick01Icon);
export const CheckCircle2 = makeIcon(CheckmarkCircle01Icon);
export const ChevronDown = makeIcon(ChevronDownIcon);
export const ChevronLeft = makeIcon(ChevronLeftIcon);
export const ChevronRight = makeIcon(ChevronRightIcon);
export const ChevronsLeft = makeIcon(ArrowLeftDoubleIcon);
export const ChevronsRight = makeIcon(ArrowRightDoubleIcon);
export const Circle = makeIcon(CircleIcon);
// Distinct glyph from CheckCircle2 — lucide 1.x renamed CheckCircle2 to
// CircleCheck upstream; beUI imports the new name directly.
export const CircleCheck = makeIcon(CircleCheckIcon);
export const CircleDot = makeIcon(CircleDotIcon);
export const CircleHelp = makeIcon(HelpCircleIcon);
export const CircleSlash = makeIcon(CircleSlashIcon);
// Distinct glyph from XCircle — lucide 1.x renamed XCircle to CircleX
// upstream; beUI imports the new name directly.
export const CircleX = makeIcon(CircleXIcon);
export const Clock = makeIcon(Clock01Icon);
export const Clock3 = makeIcon(Clock03Icon);
export const Code2 = makeIcon(CodeIcon);
export const Copy = makeIcon(Copy01Icon);
export const Cpu = makeIcon(CpuIcon);
export const Database = makeIcon(DatabaseIcon);
export const Download = makeIcon(Download01Icon);
export const ExternalLink = makeIcon(ExternalLinkIcon);
export const FileCheck2 = makeIcon(FileCheckIcon);
export const FileText = makeIcon(File02Icon);
export const Fingerprint = makeIcon(FingerPrintIcon);
export const FlaskConical = makeIcon(TestTubeIcon);
export const Gauge = makeIcon(DashboardSpeed01Icon);
export const Gem = makeIcon(GemIcon);
export const GitCompare = makeIcon(GitCompareIcon);
export const Globe = makeIcon(GlobeIcon);
// Distinct glyph from Globe (meridian-line rendering) — used for generic
// web/search-result favicons, kept separate from the Globe export above.
export const Globe2 = makeIcon(Globe02Icon);
export const Grid3x3 = makeIcon(Grid02Icon);
// DOM's global `Image` shadows the plain name, same reason lucide exports
// this as `ImageIcon` rather than `Image`.
export const ImageIcon = makeIcon(Image01Icon);
export const KeyRound = makeIcon(Key02Icon);
export const Landmark = makeIcon(Building03Icon);
export const Languages = makeIcon(LanguageCircleIcon);
export const Layers = makeIcon(Layers01Icon);
export const LayoutDashboard = makeIcon(DashboardSquare01Icon);
export const Library = makeIcon(LibraryIcon);
export const LineChart = makeIcon(ChartLineData01Icon);
export const List = makeIcon(ListViewIcon);
// The mobile drawer trigger — a real hamburger, not a list glyph.
export const Menu = makeIcon(Menu02Icon);
// Checklist glyph — distinct from the plain List export above; used for the
// agent to-do list header, not a generic bulleted list.
export const ListTodo = makeIcon(CheckListIcon);
// Loader2 is the spinner; consumers apply `animate-spin` via className, so
// the wrapper must not hardcode rotation.
export const Loader2 = makeIcon(LoaderCircleIcon);
// Same underlying glyph as Loader2 — lucide 1.x renamed Loader2 to
// LoaderCircle upstream; beUI imports both names across different files.
export const LoaderCircle = makeIcon(LoaderCircleIcon);
export const MessageSquare = makeIcon(Message01Icon);
export const MessageSquareMore = makeIcon(MessageSquareMoreIcon);
export const MessageSquarePlus = makeIcon(MessageAdd01Icon);
// Message bubble with visible text lines — distinct from the plain chat
// bubble MessageSquare above; used where the icon needs to read as
// "written response," not "chat."
export const MessageSquareText = makeIcon(MessageSquareTextIcon);
export const Moon = makeIcon(MoonIcon);
// The ChatGPT-style sidebar/panel toggle glyph — a framed panel with its
// leading column filled. Replaces the double-chevron in the sidebar's top row.
export const PanelLeft = makeIcon(LayoutLeftIcon);
// "···" — the nav's More disclosure.
export const MoreHorizontal = makeIcon(MoreHorizontalIcon);
export const NotebookPen = makeIcon(Notebook01Icon);
export const Octagon = makeIcon(OctagonIcon);
export const OctagonX = makeIcon(OctagonXIcon);
export const Paperclip = makeIcon(AttachmentIcon);
export const Pencil = makeIcon(PencilIcon);
// Pencil-with-line glyph — distinct from the plain Pencil export above;
// used for inline edit/write actions in the activity trace.
export const PencilLine = makeIcon(PencilLineIcon);
export const Play = makeIcon(PlayIcon);
export const PlugZap = makeIcon(ElectricPlugsIcon);
export const Plus = makeIcon(Add01Icon);
export const Power = makeIcon(PowerIcon);
export const RefreshCw = makeIcon(RefreshIcon);
export const RotateCcw = makeIcon(RotateLeft01Icon);
export const Save = makeIcon(FloppyDiskIcon);
export const Search = makeIcon(Search01Icon);
export const SearchCheck = makeIcon(SearchCheckIcon);
export const SearchCode = makeIcon(Search02Icon);
export const Send = makeIcon(MailSend01Icon);
export const Server = makeIcon(ServerStack01Icon);
export const Settings = makeIcon(Settings01Icon);
export const ShieldAlert = makeIcon(Shield01Icon);
export const ShieldCheck = makeIcon(SecurityCheckIcon);
export const ShieldOff = makeIcon(Shield02Icon);
export const Sigma = makeIcon(SigmaIcon);
export const SlidersHorizontal = makeIcon(SlidersHorizontalIcon);
export const Sparkles = makeIcon(SparklesIcon);
export const Square = makeIcon(SquareIcon);
// Nav glyphs the operator chose by name — pen-on-square for "New chat", a
// stocks ticker for Signal Scan, a piggy bank for Portfolio, a horse for the
// Alpha Zoo.
export const SquarePen = makeIcon(SquarePenIcon);
export const AppleStocks = makeIcon(AppleStocksIcon);
export const PiggyBank = makeIcon(PiggyBankIcon);
export const Horse = makeIcon(HorseIcon);
// A terminal glyph inside a square frame — distinct from a generic
// Wrench/tool icon; used for shell/run tool-call kinds.
export const SquareTerminal = makeIcon(SquareTerminalIcon);
export const Sun = makeIcon(Sun01Icon);
export const Target = makeIcon(Target01Icon);
export const Trash2 = makeIcon(Delete02Icon);
export const TrendingUp = makeIcon(AnalyticsUpIcon);
export const UserCircle2 = makeIcon(UserCircle02Icon);
export const Users = makeIcon(UserMultipleIcon);
export const Wallet = makeIcon(Wallet01Icon);
export const Wifi = makeIcon(Wifi01Icon);
export const WifiOff = makeIcon(WifiOff01Icon);
// Generic tool-call fallback icon (no specific action matched).
export const Wrench = makeIcon(Wrench01Icon);
export const X = makeIcon(Cancel01Icon);
export const XCircle = makeIcon(CancelCircleIcon);
export const Zap = makeIcon(FlashIcon);
