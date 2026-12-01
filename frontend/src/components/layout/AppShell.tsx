import { useState, useEffect, useRef } from 'react';
import { NavLink, Outlet, useNavigate, Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { 
  LayoutDashboard, Calendar, FileText, Utensils, BookOpen, Apple,
  ShoppingCart, PlayCircle, Library, TrendingUp, Scale, 
  CheckSquare, MessageSquare, Search, HelpCircle, User, 
  Settings, Bell, LogOut, Menu, X, Leaf, ClipboardList, Target, Check
} from 'lucide-react';
import { useAuthStore } from '../../store/authStore';
import api from '../../lib/axios';

const NAV_GROUPS = [
  {
    title: 'MAIN',
    items: [
      { name: 'Dashboard', path: '/dashboard', icon: LayoutDashboard },
      { name: 'My Daily Overview', path: '/daily-overview', icon: Calendar },
      { name: 'My Fitness Plan', path: '/plan', icon: FileText },
    ]
  },
  {
    title: 'NUTRITION',
    items: [
      { name: 'Nutrition Overview', path: '/nutrition', icon: Apple },
      { name: 'Meal Planner', path: '/meal-planner', icon: Utensils },
      { name: 'My Meals', path: '/meals', icon: CheckSquare },
      { name: 'Food Knowledge', path: '/knowledge', icon: BookOpen },
      { name: 'Food Alternatives', path: '/alternatives', icon: Search },
      { name: 'Grocery List', path: '/grocery', icon: ShoppingCart },
    ]
  },
  {
    title: 'FITNESS',
    items: [
      { name: 'Workout Planner', path: '/workout-planner', icon: Calendar },
      { name: 'Today\'s Workout', path: '/workout/today', icon: PlayCircle },
      { name: 'Workout Log', path: '/workouts', icon: ClipboardList },
      { name: 'Exercise Library', path: '/exercises', icon: Library },
      { name: 'Workout Progression', path: '/insights', icon: TrendingUp },
    ]
  },
  {
    title: 'TRACKING',
    items: [
      { name: 'My Goals', path: '/goals', icon: Target },
      { name: 'Progress & Measurements', path: '/progress', icon: Scale },
      { name: 'Weekly Insights', path: '/insights', icon: TrendingUp },
    ]
  },
  {
    title: 'AI',
    items: [
      { name: 'AuraAI Assistant', path: '/ai/chat', icon: MessageSquare },
      { name: 'Ask About Food', path: '/ai/food', icon: HelpCircle },
      { name: 'Ask About Workouts', path: '/ai/workouts', icon: HelpCircle },
    ]
  },
  {
    title: 'ACCOUNT',
    items: [
      { name: 'Profile', path: '/profile', icon: User },
      { name: 'Settings', path: '/settings', icon: Settings },
    ]
  }
];

export default function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [desktopSidebarOpen, setDesktopSidebarOpen] = useState(true);
  const [notifOpen, setNotifOpen] = useState(false);
  const [dismissedIds, setDismissedIds] = useState<string[]>(() => {
    try {
      const saved = sessionStorage.getItem('aurafit_dismissed_notifications');
      return saved ? JSON.parse(saved) : [];
    } catch {
      return [];
    }
  });
  const notifRef = useRef<HTMLDivElement>(null);

  const dismissNotificationIds = (ids: string[]) => {
    setDismissedIds(prev => {
      const next = Array.from(new Set([...prev, ...ids]));
      try {
        sessionStorage.setItem('aurafit_dismissed_notifications', JSON.stringify(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  };
  const { user, logout } = useAuthStore();
  const navigate = useNavigate();

  const today = new Date().toLocaleDateString('en-CA');
  const tzOffset = -new Date().getTimezoneOffset();

  const { data: dailySummary } = useQuery({
    queryKey: ['daily-summary', today],
    queryFn: async () => {
      const res = await api.get(`/nutrition/daily-summary?date=${today}&tz_offset_minutes=${tzOffset}`);
      return res.data;
    },
    staleTime: 60_000,
    retry: false,
  });

  const { data: todayWorkout } = useQuery({
    queryKey: ['today-workout'],
    queryFn: async () => {
      try {
        const res = await api.get('/plans/workouts/today');
        return res.data;
      } catch (e: any) {
        if (e.response?.status === 404) return null;
        throw e;
      }
    },
    staleTime: 60_000,
    retry: false,
  });

  // Build real, actionable notifications strictly from live user state (no dummy items)
  const notifications: { id: string; title: string; description: string; path: string }[] = [];
  if (todayWorkout && todayWorkout.status !== 'completed') {
    notifications.push({
      id: `workout-${todayWorkout.id}`,
      title: `Today's Workout Ready: ${todayWorkout.workout_title}`,
      description: `${todayWorkout.exercises?.length || 0} exercises scheduled`,
      path: '/workout/today',
    });
  }
  if (dailySummary && dailySummary.meal_count === 0) {
    notifications.push({
      id: `meals-${today}`,
      title: 'No meals logged today',
      description: 'Open Meal Planner or log a meal in My Meals',
      path: '/meal-planner',
    });
  }

  const unreadNotifications = notifications.filter(n => !dismissedIds.includes(n.id));

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (notifRef.current && !notifRef.current.contains(e.target as Node)) {
        setNotifOpen(false);
      }
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setNotifOpen(false);
    };
    if (notifOpen) {
      document.addEventListener('mousedown', handleClickOutside);
      document.addEventListener('keydown', handleEscape);
    }
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [notifOpen]);

  const handleLogout = async () => {
    try {
      await api.post('/auth/logout');
    } catch (e) {
      // Ignore
    } finally {
      logout();
      navigate('/');
    }
  };

  return (
    <div className="h-screen flex overflow-hidden bg-cream selection:bg-forest/20 selection:text-forest">
      
      {/* Mobile sidebar backdrop */}
      {sidebarOpen && (
        <div 
          className="fixed inset-0 z-40 bg-charcoal/50 backdrop-blur-sm lg:hidden transition-opacity fade-in"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      {/* Sidebar */}
      <aside 
        className={`fixed inset-y-0 left-0 z-50 bg-surface border-r border-forest/10 flex flex-col h-full transition-all duration-300 ease-in-out shrink-0
          ${sidebarOpen ? 'translate-x-0 w-72' : '-translate-x-full w-72'} 
          ${desktopSidebarOpen ? 'lg:translate-x-0 lg:static lg:w-72' : 'lg:-translate-x-full lg:absolute lg:w-0 lg:overflow-hidden lg:opacity-0'}
        `}
      >
        <div className="h-16 flex items-center justify-between px-6 border-b border-forest/10 bg-surface shrink-0">
          <Link to="/dashboard" className="flex items-center gap-2 outline-none group">
            <Leaf className="text-forest w-6 h-6 transition-transform group-hover:scale-110" />
            <span className="text-2xl font-heading font-semibold text-forest">AuraFIT</span>
          </Link>
          <div className="flex items-center">
            <button onClick={() => setDesktopSidebarOpen(false)} className="hidden lg:flex text-stone hover:text-forest transition-colors" title="Collapse sidebar">
              <Menu className="w-5 h-5" />
            </button>
            <button onClick={() => setSidebarOpen(false)} className="lg:hidden text-stone hover:text-forest">
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto py-6 px-4 space-y-8 custom-scrollbar">
          {NAV_GROUPS.map((group, i) => (
            <div key={i}>
              <h3 className="px-3 text-xs font-semibold text-stone uppercase tracking-wider mb-2">
                {group.title}
              </h3>
              <ul className="space-y-1">
                {group.items.map((item, j) => {
                  const Icon = item.icon;
                  return (
                    <li key={j}>
                      <NavLink
                        to={item.path}
                        onClick={() => setSidebarOpen(false)}
                        className={({ isActive }) => 
                          `flex items-center gap-3 px-3 py-2 rounded-sm text-sm font-medium transition-all group ${
                            isActive 
                              ? 'bg-forest text-cream shadow-sm' 
                              : 'text-charcoal hover:bg-forest/10 hover:text-forest'
                          }`
                        }
                      >
                        <Icon className="w-4 h-4 shrink-0" />
                        <span>{item.name}</span>
                      </NavLink>
                    </li>
                  );
                })}
                {group.title === 'ACCOUNT' && (
                  <li>
                    <button
                      onClick={handleLogout}
                      className="w-full flex items-center gap-3 px-3 py-2 rounded-sm text-sm font-medium text-terracotta hover:bg-terracotta/10 transition-all group"
                    >
                      <LogOut className="w-4 h-4 shrink-0" />
                      <span>Logout</span>
                    </button>
                  </li>
                )}
              </ul>
            </div>
          ))}
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0 h-full overflow-hidden transition-all duration-300">
        
        {/* Topbar */}
        <header className="h-16 bg-cream border-b border-forest/10 flex items-center justify-between px-4 sm:px-6 lg:px-8 shrink-0 z-30 relative shadow-sm transition-all duration-300">
          <div className="flex items-center">
            <button
              onClick={() => setSidebarOpen(true)}
              className="lg:hidden text-charcoal hover:text-forest mr-4"
            >
              <Menu className="w-6 h-6" />
            </button>
            {!desktopSidebarOpen && (
              <button
                onClick={() => setDesktopSidebarOpen(true)}
                className="hidden lg:block text-charcoal hover:text-forest mr-4 transition-colors"
                title="Expand sidebar"
              >
                <Menu className="w-6 h-6" />
              </button>
            )}
            <h2 className="text-lg font-heading text-forest font-medium hidden sm:block">
              {/* Dynamic title could go here based on route */}
              Welcome back
            </h2>
          </div>
          <div className="flex items-center gap-4">
            <div className="relative" ref={notifRef}>
              <button
                type="button"
                onClick={() => setNotifOpen(prev => !prev)}
                aria-label="Notifications"
                aria-expanded={notifOpen}
                className="p-1.5 text-stone hover:text-forest transition-colors relative rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-forest"
              >
                <Bell className="w-5 h-5" />
                {unreadNotifications.length > 0 && (
                  <span className="absolute top-1 right-1 w-2 h-2 bg-terracotta rounded-full" aria-hidden="true"></span>
                )}
              </button>

              {notifOpen && (
                <div
                  role="dialog"
                  aria-label="Notifications"
                  className="fixed inset-x-4 top-16 sm:absolute sm:inset-x-auto sm:right-0 sm:top-auto sm:mt-2 sm:w-80 bg-surface border border-border rounded-sm shadow-lg z-50 overflow-hidden fade-in"
                >
                  <div className="px-4 py-3 border-b border-border bg-cream flex items-center justify-between">
                    <span className="text-sm font-semibold text-forest">Notifications</span>
                    {unreadNotifications.length > 0 && (
                      <button
                        type="button"
                        onClick={() => dismissNotificationIds(notifications.map(n => n.id))}
                        className="text-xs text-stone hover:text-forest flex items-center gap-1"
                      >
                        <Check className="w-3 h-3" /> Mark all read
                      </button>
                    )}
                  </div>
                  <div className="max-h-72 overflow-y-auto divide-y divide-border">
                    {notifications.length === 0 ? (
                      <div className="p-6 text-center text-sm text-stone">
                        You're all caught up! No new notifications.
                      </div>
                    ) : (
                      notifications.map((n) => {
                        const isUnread = !dismissedIds.includes(n.id);
                        return (
                          <button
                            key={n.id}
                            type="button"
                            onClick={() => {
                              dismissNotificationIds([n.id]);
                              setNotifOpen(false);
                              navigate(n.path);
                            }}
                            className={`w-full text-left px-4 py-3 hover:bg-background transition-colors flex items-start gap-2.5 ${isUnread ? 'bg-forest/5' : ''}`}
                          >
                            {isUnread && <span className="w-2 h-2 rounded-full bg-terracotta mt-1.5 shrink-0" />}
                            <div className="min-w-0">
                              <p className="text-sm font-medium text-charcoal leading-snug">{n.title}</p>
                              <p className="text-xs text-stone mt-0.5">{n.description}</p>
                            </div>
                          </button>
                        );
                      })
                    )}
                  </div>
                </div>
              )}
            </div>
            <Link 
              to="/profile" 
              className="w-8 h-8 rounded-full bg-forest text-cream flex items-center justify-center font-medium text-sm hover:ring-2 hover:ring-forest hover:ring-offset-2 transition-all outline-none"
              title="Go to Profile"
            >
              {user?.email?.charAt(0).toUpperCase() || 'U'}
            </Link>
          </div>
        </header>

        {/* Page Content */}
        <main className="flex-1 overflow-y-auto bg-cream p-4 sm:p-6 lg:p-8 custom-scrollbar">
          <div className="max-w-6xl mx-auto slide-up w-full h-full">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
