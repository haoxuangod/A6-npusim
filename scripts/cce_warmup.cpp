// Linux CANN: one audited, single-host-thread, fixed-shape submission path.
#include <acl/acl_rt.h>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <dlfcn.h>
#include <map>
#include <mutex>
#include <openssl/sha.h>
#include <sstream>
#include <string>
#include <sys/syscall.h>
#include <unistd.h>
#include <vector>

namespace {
#define NEXT(fn) reinterpret_cast<decltype(&fn)>(dlsym(RTLD_NEXT, #fn))
thread_local bool busy;
struct Guard {
  Guard() { busy = true; }
  ~Guard() { busy = false; }
};
struct Record {
  aclrtFuncHandle f{};
  aclrtArgsHandle h{};
  bool ready{};
  size_t total{};
  std::vector<std::vector<unsigned char>> data;
};
thread_local std::map<aclrtArgsHandle, Record> records;
struct Binding {
  aclrtBinHandle bin;
  std::string name;
};
struct Target {
  std::string digest, api;
  void *function{}, *stream{};
  uint32_t blocks{};
  bool done{};
};
struct Session {
  std::mutex lock;
  std::map<aclrtBinHandle, std::string> bins;
  std::map<aclrtFuncHandle, Binding> bindings;
  pid_t pid{};
  int fd{-1};
  std::map<std::string, Target> targets;
  std::atomic<bool> failed{false};
  Session() {
    auto names = getenv("A6_WARM_SPEC"), out = getenv("A6_WARM_FD"),
         id = getenv("A6_WARM_PID");
    if (!names || !out || !id || atoi(id) != getpid())
      return;
    pid = getpid();
    fd = atoi(out);
    std::istringstream entries(names);
    std::string row;
    while (std::getline(entries, row, ',')) {
      std::istringstream spec(row);
      std::string name, blocks;
      Target t;
      std::getline(spec, name, ':');
      std::getline(spec, t.digest, ':');
      std::getline(spec, blocks, ':');
      std::getline(spec, t.api);
      t.blocks = strtoul(blocks.c_str(), nullptr, 10);
      if (!t.blocks || t.digest.size() != 64 ||
          !targets.emplace(name, t).second)
        failed = true;
    }
  }
};
Session &session() {
  static auto *instance = new Session;
  return *instance;
}
// Restore inherited loader settings for subsequent execs, not the parent.
__attribute__((constructor)) static void bind_host() {
  if (session().pid != getpid())
    return;
  if (auto old = getenv("A6_WARM_PREVIOUS"))
    setenv("LD_PRELOAD", old, 1);
  else
    unsetenv("LD_PRELOAD");
  for (auto k : {"A6_WARM_SPEC", "A6_WARM_PREVIOUS", "A6_WARM_PID",
                 "A6_WARM_TARGETS", "A6_WARM_FD"})
    unsetenv(k);
}
bool active() { return !busy && session().pid == getpid(); }
aclError reject(const char *why, aclError rc = 1) {
  session().failed = true;
  dprintf(session().fd, "failed %s rc=%d\n", why, rc);
  return rc;
}
// Independent, caller-owned storage through warm synchronization. Never
// dereference the runtime's opaque handle or launch twice with that handle.
struct Copy {
  std::vector<unsigned char> handle, args;
  Record saved;
  aclError build(Record &r) {
    auto hs = NEXT(aclrtKernelArgsGetHandleMemSize);
    auto as = NEXT(aclrtKernelArgsGetMemSize);
    auto init = NEXT(aclrtKernelArgsInitByUserMem);
    auto add = NEXT(aclrtKernelArgsAppend);
    auto finish = NEXT(aclrtKernelArgsFinalize);
    if (!hs || !as || !init || !add || !finish)
      return reject("args-api");
    size_t h = 0, a = 0;
    if (auto rc = hs(r.f, &h))
      return rc;
    if (auto rc = as(r.f, r.total, &a))
      return rc;
    if (!h || a < r.total || h > 1048576 || a > 1048576)
      return reject("args-size");
    handle.resize(h);
    args.resize(a);
    if (auto rc = init(r.f, handle.data(), args.data(), a))
      return rc;
    for (auto &v : r.data) {
      aclrtParamHandle p{};
      if (auto rc = add(handle.data(), v.data(), v.size(), &p))
        return rc;
    }
    return finish(handle.data());
  }
};

template <class Warm, class Formal>
aclError launch(const char *api, aclrtFuncHandle f, uint32_t n, aclrtStream s,
                Warm warm, Formal formal, Copy *storage = nullptr) {
  if (!active())
    return formal();
  Guard guard;
  auto &state = session();
  std::unique_lock<std::mutex> lock(state.lock);
  auto found = state.bindings.find(f);
  if (found == state.bindings.end())
    return reject("unknown-function");
  auto binding = found->second;
  auto it = state.targets.find(binding.name);
  if (it == state.targets.end()) {
    lock.unlock();
    return formal();
  }
  if (syscall(SYS_gettid) != getpid())
    return reject("thread");
  if (state.failed)
    return 1;
  auto &t = it->second;
  auto name = it->first.c_str();
  if (state.bins.at(binding.bin) != t.digest || t.blocks != n || t.api != api)
    return reject("identity");
  lock.unlock();
  if (t.done) {
    if (t.function != f || t.stream != s || t.blocks != n)
      return reject("target-drift");
    return formal();
  }
  auto capture = NEXT(aclmdlRICaptureGetInfo);
  auto sync = NEXT(aclrtSynchronizeStream);
  aclmdlRICaptureStatus status = ACL_MODEL_RI_CAPTURE_STATUS_INVALIDATED;
  aclmdlRI model{};
  if (!s || !n || !capture || !sync || capture(s, &status, &model) ||
      status != ACL_MODEL_RI_CAPTURE_STATUS_NONE)
    return reject("capture-or-stream");
  dprintf(state.fd, "hit %s %s blocks=%u stream=%p sha256=%s\n", name, api, n,
          s, t.digest.c_str());
  if (auto rc = warm())
    return reject("warm", rc);
  dprintf(state.fd, "warm_rc=0 %s\n", name);
  if (auto rc = sync(s)) {
    // Completion is unknown. Hold every shim-owned byte until process exit.
    if (storage)
      (void)new Copy(std::move(*storage));
    return reject("sync", rc);
  }
  dprintf(state.fd, "sync_rc=0 %s\n", name);
  t.function = f;
  t.stream = s;
  t.done = true;
  auto rc = formal();
  dprintf(state.fd, "formal_rc=%d %s\n", rc, name);
  return rc ? reject("formal", rc) : rc;
}
} // namespace

#define REAL(fn)                                                               \
  auto real = NEXT(fn);                                                        \
  if (!real)                                                                   \
  return reject(#fn)
aclError aclrtBinaryLoadFromData(const void *p, size_t z,
                                 const aclrtBinaryLoadOptions *opts,
                                 aclrtBinHandle *out) {
  REAL(aclrtBinaryLoadFromData);
  if (!active())
    return real(p, z, opts, out);
  Guard guard;
  unsigned char hash[SHA256_DIGEST_LENGTH];
  char text[65]{};
  if (p && z >= 4 && !memcmp(p, "\177ELF", 4) &&
      SHA256(static_cast<const unsigned char *>(p), z, hash))
    for (size_t i = 0; i < sizeof(hash); ++i)
      snprintf(text + i * 2, 3, "%02x", hash[i]);
  auto rc = real(p, z, opts, out);
  if (!rc) {
    auto &st = session();
    std::lock_guard<std::mutex> lock(st.lock);
    if (!out || !*out || !st.bins.emplace(*out, text).second)
      reject("binary-conflict");
  }
  return rc;
}
aclError aclrtBinaryGetFunction(aclrtBinHandle bin, const char *name,
                                aclrtFuncHandle *out) {
  REAL(aclrtBinaryGetFunction);
  if (!active())
    return real(bin, name, out);
  Guard guard;
  auto rc = real(bin, name, out);
  if (rc)
    return rc;
  auto &st = session();
  std::lock_guard<std::mutex> lock(st.lock);
  if (!out || !*out || !name || !st.bins.count(bin)) {
    reject("unknown-binary");
    return rc;
  }
  auto [it, added] = st.bindings.emplace(*out, Binding{bin, name});
  if (!added && (it->second.bin != bin || it->second.name != name))
    reject("handle-conflict");
  if (st.targets.count(name))
    for (auto &[h, b] : st.bindings)
      if (h != *out && b.name == name)
        reject("name-conflict");
  return rc;
}
aclError aclrtBinaryUnLoad(aclrtBinHandle bin) {
  REAL(aclrtBinaryUnLoad);
  if (!active())
    return real(bin);
  Guard guard;
  auto &st = session();
  {
    std::lock_guard<std::mutex> lock(st.lock);
    st.bins.erase(bin);
    for (auto i = st.bindings.begin(); i != st.bindings.end();) {
      if (i->second.bin == bin) {
        for (auto a = records.begin(); a != records.end();)
          if (a->second.f == i->first)
            a = records.erase(a);
          else
            ++a;
        i = st.bindings.erase(i);
      } else
        ++i;
    }
  }
  return real(bin);
}
aclError aclrtKernelArgsInit(aclrtFuncHandle f, aclrtArgsHandle *h) {
  REAL(aclrtKernelArgsInit);
  if (!active())
    return real(f, h);
  Guard guard;
  auto rc = real(f, h);
  if (!rc && h && *h) {
    auto &st = session();
    std::lock_guard<std::mutex> lock(st.lock);
    auto it = st.bindings.find(f);
    records.erase(*h);
    if (it != st.bindings.end() && st.targets.count(it->second.name)) {
      auto &r = records[*h];
      r.h = *h;
      r.f = f;
    }
  }
  return rc;
}
aclError aclrtKernelArgsAppend(aclrtArgsHandle h, void *p, size_t z,
                               aclrtParamHandle *out) {
  REAL(aclrtKernelArgsAppend);
  if (!active())
    return real(h, p, z, out);
  Guard guard;
  auto rc = real(h, p, z, out);
  auto it = records.find(h);
  if (it == records.end())
    return rc;
  auto &record = it->second;
  if (rc || !h || record.h != h || record.ready || !p || !z ||
      z > 65536 - record.total)
    records.erase(h);
  else {
    auto b = static_cast<unsigned char *>(p);
    record.data.emplace_back(b, b + z);
    record.total += z;
  }
  return rc;
}
aclError aclrtKernelArgsFinalize(aclrtArgsHandle h) {
  REAL(aclrtKernelArgsFinalize);
  if (!active())
    return real(h);
  Guard guard;
  auto rc = real(h);
  auto it = records.find(h);
  if (it == records.end())
    return rc;
  auto &record = it->second;
  if (rc || record.h != h || record.ready || !record.total)
    records.erase(h);
  else
    record.ready = true;
  return rc;
}
aclError aclrtKernelArgsAppendPlaceHolder(aclrtArgsHandle h,
                                          aclrtParamHandle *p) {
  REAL(aclrtKernelArgsAppendPlaceHolder);
  if (active())
    records.erase(h);
  return real(h, p);
}
aclError aclrtKernelArgsParaUpdate(aclrtArgsHandle h, aclrtParamHandle p,
                                   void *v, size_t z) {
  REAL(aclrtKernelArgsParaUpdate);
  if (active())
    records.erase(h);
  return real(h, p, v, z);
}
aclError aclrtKernelArgsInitByUserMem(aclrtFuncHandle f, aclrtArgsHandle h,
                                      void *p, size_t z) {
  REAL(aclrtKernelArgsInitByUserMem);
  if (active())
    records.erase(h);
  return real(f, h, p, z);
}
aclError aclrtLaunchKernelWithConfig(aclrtFuncHandle f, uint32_t n,
                                     aclrtStream s, aclrtLaunchKernelCfg *c,
                                     aclrtArgsHandle h, void *reserved) {
  REAL(aclrtLaunchKernelWithConfig);
  auto formal = [&] { return real(f, n, s, c, h, reserved); };
  if (!active())
    return formal();
  Record r;
  if (auto it = records.find(h); it != records.end() && it->second.f == f) {
    r = std::move(it->second);
    records.erase(it);
  }
  Copy copy;
  return launch(
      __func__, f, n, s,
      [&]() -> aclError {
        if (reserved || !r.ready || r.h != h || r.f != f)
          return reject("opaque");
        copy.saved = std::move(r);
        if (auto rc = copy.build(copy.saved))
          return rc;
        return real(f, n, s, c, copy.handle.data(), nullptr);
      },
      formal, &copy);
}
aclError aclrtLaunchKernel(aclrtFuncHandle f, uint32_t n, const void *p,
                           size_t z, aclrtStream s) {
  REAL(aclrtLaunchKernel);
  auto call = [&] { return real(f, n, p, z, s); };
  return launch(__func__, f, n, s, call, call);
}
aclError aclrtLaunchKernelV2(aclrtFuncHandle f, uint32_t n, const void *p,
                             size_t z, aclrtLaunchKernelCfg *c, aclrtStream s) {
  REAL(aclrtLaunchKernelV2);
  auto call = [&] { return real(f, n, p, z, c, s); };
  return launch(__func__, f, n, s, call, call);
}
aclError aclrtLaunchKernelWithHostArgs(aclrtFuncHandle f, uint32_t n,
                                       aclrtStream s, aclrtLaunchKernelCfg *c,
                                       void *p, size_t z,
                                       aclrtPlaceHolderInfo *ph, size_t count) {
  REAL(aclrtLaunchKernelWithHostArgs);
  Copy storage;
  auto &copy = storage.args;
  return launch(
      __func__, f, n, s,
      [&]() -> aclError {
        if (ph || count || !p || !z || z > 65536)
          return reject("host-args");
        copy.resize(z);
        memcpy(copy.data(), p, z);
        return real(f, n, s, c, copy.data(), z, nullptr, 0);
      },
      [&] { return real(f, n, s, c, p, z, ph, count); }, &storage);
}
