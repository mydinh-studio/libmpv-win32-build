// uia_walker.exe <pid> <seconds> <log>
//
// Walks a process's main window the way screen readers and automation tools
// do, in a loop, until the time is up or the process ends:
//   * UI Automation (COM CUIAutomation, RawViewWalker: FirstChild, Name,
//     NextSibling, recursively). For Flutter's HWND this goes through
//     UIAutomationCore's MSAA proxy, the path in flutter/flutter#195399.
//   * MSAA directly: get_accChildCount, then get_accChild(1..n) and
//     get_accName on each child, recursively.
// The managed System.Windows.Automation client only sees the FLUTTERVIEW
// pane and never reaches Flutter's semantics tree, so it proves nothing.
// Prints and logs "RESULT walks=<n> elements=<n> vanished=<n> exited=<0|1>".
#include <windows.h>
#include <oleacc.h>
#include <uiautomation.h>

#include <chrono>
#include <cstdio>
#include <cstdlib>

#pragma comment(lib, "oleacc.lib")
#pragma comment(lib, "ole32.lib")
#pragma comment(lib, "oleaut32.lib")
#pragma comment(lib, "user32.lib")

static long long g_elements = 0;
static long long g_vanished = 0;
static long long g_msaa = 0;

struct FindWindowData {
  DWORD pid;
  HWND hwnd;
};

static BOOL CALLBACK FindMainWindow(HWND hwnd, LPARAM param) {
  auto* data = reinterpret_cast<FindWindowData*>(param);
  DWORD pid = 0;
  GetWindowThreadProcessId(hwnd, &pid);
  if (pid == data->pid && IsWindowVisible(hwnd) &&
      GetWindow(hwnd, GW_OWNER) == nullptr) {
    data->hwnd = hwnd;
    return FALSE;
  }
  return TRUE;
}

// MSAA has to start at Flutter's own child window: on the top-level window
// the standard MSAA proxy answers get_accChild(1) with E_INVALIDARG for a
// child HWND and never reaches Flutter's IAccessible.
static BOOL CALLBACK FindFlutterView(HWND hwnd, LPARAM param) {
  wchar_t name[64] = {};
  GetClassNameW(hwnd, name, 64);
  if (wcscmp(name, L"FLUTTERVIEW") == 0) {
    *reinterpret_cast<HWND*>(param) = hwnd;
    return FALSE;
  }
  return TRUE;
}

static void WalkUia(IUIAutomationTreeWalker* walker,
                    IUIAutomationElement* element, int depth) {
  if (depth > 64) return;
  IUIAutomationElement* child = nullptr;
  if (FAILED(walker->GetFirstChildElement(element, &child))) {
    ++g_vanished;
    return;
  }
  while (child) {
    ++g_elements;
    BSTR name = nullptr;
    if (FAILED(child->get_CurrentName(&name))) ++g_vanished;
    SysFreeString(name);
    WalkUia(walker, child, depth + 1);
    IUIAutomationElement* next = nullptr;
    HRESULT hr = walker->GetNextSiblingElement(child, &next);
    child->Release();
    if (FAILED(hr)) {
      ++g_vanished;
      break;
    }
    child = next;
  }
}

static void WalkMsaa(IAccessible* acc, int depth) {
  if (depth > 64) return;
  long count = 0;
  if (FAILED(acc->get_accChildCount(&count))) {
    ++g_vanished;
    return;
  }
  // Ask one past the end too: a stale count is what a real client holds.
  for (long i = 1; i <= count + 1; ++i) {
    VARIANT id;
    VariantInit(&id);
    id.vt = VT_I4;
    id.lVal = i;
    IDispatch* disp = nullptr;
    HRESULT hr = acc->get_accChild(id, &disp);
    if (FAILED(hr) || !disp) {
      if (i <= count) ++g_vanished;
      continue;
    }
    ++g_elements;
    ++g_msaa;
    IAccessible* child = nullptr;
    if (SUCCEEDED(disp->QueryInterface(IID_IAccessible,
                                       reinterpret_cast<void**>(&child)))) {
      VARIANT self;
      VariantInit(&self);
      self.vt = VT_I4;
      self.lVal = CHILDID_SELF;
      BSTR name = nullptr;
      child->get_accName(self, &name);
      SysFreeString(name);
      WalkMsaa(child, depth + 1);
      child->Release();
    }
    disp->Release();
  }
}

int wmain(int argc, wchar_t** argv) {
  if (argc < 4) {
    fwprintf(stderr, L"usage: uia_walker <pid> <seconds> <log>\n");
    return 2;
  }
  const DWORD pid = static_cast<DWORD>(_wtoi(argv[1]));
  const double seconds = _wtof(argv[2]);
  FILE* log = _wfopen(argv[3], L"w");
  if (!log) return 2;

  HANDLE process = OpenProcess(SYNCHRONIZE, FALSE, pid);
  if (!process) {
    fprintf(log, "SETUP no process %lu\n", pid);
    return 2;
  }
  FindWindowData data{pid, nullptr};
  EnumWindows(FindMainWindow, reinterpret_cast<LPARAM>(&data));
  if (!data.hwnd) {
    fprintf(log, "SETUP no window for %lu\n", pid);
    return 2;
  }

  HWND flutter_view = nullptr;
  EnumChildWindows(data.hwnd, FindFlutterView,
                   reinterpret_cast<LPARAM>(&flutter_view));
  if (!flutter_view) {
    fprintf(log, "SETUP no FLUTTERVIEW child window\n");
    return 2;
  }

  CoInitializeEx(nullptr, COINIT_MULTITHREADED);
  IUIAutomation* uia = nullptr;
  if (FAILED(CoCreateInstance(__uuidof(CUIAutomation), nullptr,
                              CLSCTX_INPROC_SERVER, __uuidof(IUIAutomation),
                              reinterpret_cast<void**>(&uia)))) {
    fprintf(log, "SETUP no CUIAutomation\n");
    return 2;
  }
  IUIAutomationTreeWalker* walker = nullptr;
  uia->get_RawViewWalker(&walker);

  const auto start = std::chrono::steady_clock::now();
  long long walks = 0;
  bool exited = false;
  while (std::chrono::duration<double>(std::chrono::steady_clock::now() -
                                       start)
             .count() < seconds) {
    if (WaitForSingleObject(process, 0) == WAIT_OBJECT_0) {
      exited = true;
      break;
    }
    // Fresh roots each walk, as a client attaching anew would.
    IUIAutomationElement* root = nullptr;
    if (SUCCEEDED(uia->ElementFromHandle(data.hwnd, &root)) && root) {
      WalkUia(walker, root, 0);
      root->Release();
    } else {
      ++g_vanished;
    }
    IAccessible* acc = nullptr;
    if (SUCCEEDED(AccessibleObjectFromWindow(
            flutter_view, static_cast<DWORD>(OBJID_CLIENT), IID_IAccessible,
            reinterpret_cast<void**>(&acc))) &&
        acc) {
      WalkMsaa(acc, 0);
      acc->Release();
    } else {
      ++g_vanished;
    }
    ++walks;
    if (walks % 200 == 0) {
      fprintf(log, "walk %lld elements %lld vanished %lld\n", walks,
              g_elements, g_vanished);
      fflush(log);
    }
  }
  if (!exited && WaitForSingleObject(process, 0) == WAIT_OBJECT_0)
    exited = true;
  const double elapsed = std::chrono::duration<double>(
                             std::chrono::steady_clock::now() - start)
                             .count();
  fprintf(log,
          "RESULT walks=%lld elements=%lld vanished=%lld exited=%d "
          "seconds=%.0f msaa=%lld\n",
          walks, g_elements, g_vanished, exited ? 1 : 0, elapsed, g_msaa);
  printf("RESULT walks=%lld elements=%lld vanished=%lld exited=%d "
         "seconds=%.0f msaa=%lld\n",
         walks, g_elements, g_vanished, exited ? 1 : 0, elapsed, g_msaa);
  fclose(log);
  walker->Release();
  uia->Release();
  CoUninitialize();
  return 0;
}
