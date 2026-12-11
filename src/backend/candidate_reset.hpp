#pragma once

static bool candidate_reset_available = false;

#if defined(__x86_64__)
// The native API clears learned entries and then adds a block-list entry.
// The final byte normally requests a candidate refresh. Value 2 requests
// the same refresh but skips the block-list call in the checked native code.
struct CandidateResetLayout {
  uintptr_t firstCall, secondCall, patch, addToBlockList, returnFromRemove;
  int32_t refreshOffset;
  std::array<unsigned char, 5> first, second;
  std::array<unsigned char, 14> log;
};

static constexpr CandidateResetLayout candidate_reset_layouts[] = {
    // macOS 2.2.3.657
    {0x100dc2875, 0x100dc2980, 0x100dc2f33, 0x100dc30e8, 0x100dc3129, -0x19f,
     {0xe8, 0x26, 0x05, 0x00, 0x00}, {0xe8, 0x1b, 0x04, 0x00, 0x00},
     {0xe8, 0x58, 0xa4, 0x1f, 0x00, 0x83, 0xf8, 0xff, 0x0f, 0x8c, 0xa7, 0x01,
      0x00, 0x00}},
};

extern "C" const unsigned char candidate_reset_guard[], candidate_reset_data[],
    candidate_reset_end[];
asm(".pushsection .rodata\n"
    ".hidden candidate_reset_guard, candidate_reset_data, candidate_reset_end\n"
    "candidate_reset_guard:\n"
    "movq 8(%rbp), %rax\n"
    "cmpq candidate_reset_data(%rip), %rax\n"
    "je 1f\n"
    "cmpq candidate_reset_data+8(%rip), %rax\n"
    "jne 2f\n"
    "1: movq 0(%rbp), %rax\n"
    "movslq candidate_reset_data+32(%rip), %rcx\n"
    "cmpb $2, (%rax,%rcx)\n"
    "je 3f\n"
    "2: jmp *candidate_reset_data+16(%rip)\n"
    "3: jmp *candidate_reset_data+24(%rip)\n"
    "candidate_reset_data:\n"
    ".zero 36\n"
    "candidate_reset_end:\n"
    ".popsection\n");

static bool install_legacy_candidate_reset() {
  const auto guard = reinterpret_cast<uintptr_t>(candidate_reset_guard);
  const auto dataSize = reinterpret_cast<uintptr_t>(candidate_reset_data) - guard;
  const auto size = reinterpret_cast<uintptr_t>(candidate_reset_end) - guard;
  const auto pageSize = size_t(getpagesize());

  for (const auto &layout : candidate_reset_layouts) {
    auto *site = reinterpret_cast<unsigned char *>(layout.patch);
    if (size > layout.addToBlockList - layout.patch ||
        size > pageSize - layout.patch % pageSize ||
        std::none_of(mapped_image_ranges.begin(), mapped_image_ranges.end(),
                     [&](const auto &r) {
                       return r.first <= layout.firstCall &&
                              layout.returnFromRemove < r.second;
                     }) ||
        memcmp(reinterpret_cast<const void *>(layout.firstCall),
               layout.first.data(), layout.first.size()) ||
        memcmp(reinterpret_cast<const void *>(layout.secondCall),
               layout.second.data(), layout.second.size()) ||
        memcmp(site, layout.log.data(), layout.log.size()))
      continue;

    auto *page = reinterpret_cast<void *>(layout.patch - layout.patch % pageSize);
    if (mprotect(page, pageSize, PROT_READ | PROT_WRITE))
      return false;
    memcpy(site, candidate_reset_guard, dataSize);
    const uintptr_t targets[] = {layout.firstCall + layout.first.size(),
                                 layout.secondCall + layout.second.size(),
                                 layout.addToBlockList, layout.returnFromRemove};
    memcpy(site + dataSize, targets, sizeof(targets));
    memcpy(site + dataSize + sizeof(targets), &layout.refreshOffset,
           sizeof(layout.refreshOffset));
    if (mprotect(page, pageSize, PROT_READ | PROT_EXEC)) {
      perror("restore candidate reset code protection");
      _exit(92);
    }
    return true;
  }
  return false;
}

// Native libc++ string storage used by the core's dictionary command. The
// borrowed word is only read by RemoveUserDictItem::Run; only the syllable
// returned by the core may own a buffer.
struct CandidateResetString {
  struct Long {
    size_t capacity, size;
    const char *data;
  };
  alignas(Long) std::array<unsigned char, sizeof(Long)> storage{};

  bool isLong() const { return storage[0] & 1; }
  Long longValue() const {
    Long value;
    memcpy(&value, storage.data(), sizeof(value));
    return value;
  }
  bool empty() const { return isLong() ? !longValue().size : !storage[0]; }

  static CandidateResetString borrowed(const char *data, size_t size) {
    CandidateResetString value;
    if (size < value.storage.size() - 1) {
      value.storage[0] = uint8_t(size * 2);
      memcpy(value.storage.data() + 1, data, size);
    } else {
      const Long longWord{1, size, data};
      memcpy(value.storage.data(), &longWord, sizeof(longWord));
    }
    return value;
  }
};
static_assert(sizeof(CandidateResetString) == 24);

extern "C" __attribute__((used, visibility("hidden"))) void
candidate_reset_remove_learning(const char *word, size_t length,
                                const void *candidate) {
  struct {
    CandidateResetString syllable;
    CandidateResetString word;
  } command{};
  using GetSyllable = void (*)(CandidateResetString *, const void *);
  reinterpret_cast<GetSyllable>(0x100d070e0)(&command.syllable, candidate);
  if (!command.syllable.empty()) {
    command.word = CandidateResetString::borrowed(word, length);
    // Run normally gets the ResourceMgr from its command executor. A
    // zero-initialized executor makes it query the engine's shared manager.
    std::array<uintptr_t, 4> executor{};
    using Remove = bool (*)(const void *, void *);
    reinterpret_cast<Remove>(0x100a904b0)(&command, executor.data());
  }
  if (command.syllable.isLong())
    reinterpret_cast<void (*)(const void *)>(0x1021260f8)(
        command.syllable.longValue().data);
}

// 3.0.3.697 adds a spelling-scoped block directly from SetOption for the
// displayed form and tail-calls Add via RemoveHelper for the simplified form.
// Both paths enter Add with SetOption's return address and frame intact.
extern "C" void candidate_reset_scoped_add();
asm(".pushsection .text\n"
    ".hidden candidate_reset_scoped_add\n"
    "candidate_reset_scoped_add:\n"
    "movq (%rsp), %r10\n"
    "movabsq $0x10112bce8, %r11\n"
    "cmpq %r11, %r10\n"
    "je 1f\n"
    "movabsq $0x10112be10, %r11\n"
    "cmpq %r11, %r10\n"
    "jne 2f\n"
    "1: cmpb $2, -0x19f(%rbp)\n"
    "jne 2f\n"
    "movq %rsi, %rdi\n"
    "movq %rdx, %rsi\n"
    "leaq -0x170(%rbp), %rdx\n"
    "subq $8, %rsp\n"
    "call candidate_reset_remove_learning\n"
    "addq $8, %rsp\n"
    "retq\n"
    "2: pushq %rbp\n"
    "movq %rsp, %rbp\n"
    "pushq %r14\n"
    "pushq %rbx\n"
    "subq $0x20, %rsp\n"
    "testq %r8, %r8\n"
    "movabsq $0x100c0d09e, %r11\n"
    "jmp *%r11\n"
    ".popsection\n");

template <size_t N>
static bool candidate_reset_matches(uintptr_t address,
                                    const std::array<unsigned char, N> &bytes) {
  return std::any_of(mapped_image_ranges.begin(), mapped_image_ranges.end(),
                     [&](const auto &r) {
                       return r.first <= address && address + N <= r.second;
                     }) &&
         memcmp(reinterpret_cast<const void *>(address), bytes.data(), N) == 0;
}

static bool install_scoped_candidate_reset() {
  constexpr uintptr_t add = 0x100c0d090;
  constexpr std::array<unsigned char, 14> prologue{
      0x55, 0x48, 0x89, 0xe5, 0x41, 0x56, 0x53, 0x48, 0x83, 0xec, 0x20, 0x4d,
      0x85, 0xc0};
  constexpr std::array<unsigned char, 5> first{0xe8, 0xa8, 0x13, 0xae, 0xff};
  constexpr std::array<unsigned char, 5> second{0xe8, 0xb0, 0x04, 0x00, 0x00};
  constexpr std::array<unsigned char, 6> tail{0x5d, 0xe9, 0x45, 0x0d, 0xae, 0xff};
  constexpr std::array<unsigned char, 9> refresh{
      0x80, 0xbd, 0x61, 0xfe, 0xff, 0xff, 0x00, 0x74, 0x0d};
  constexpr std::array<unsigned char, 13> syllable{
      0x55, 0x48, 0x89, 0xe5, 0x41, 0x57, 0x41, 0x56, 0x53, 0x48, 0x83, 0xec, 0x58};
  constexpr std::array<unsigned char, 11> remove{
      0x55, 0x48, 0x89, 0xe5, 0x41, 0x57, 0x41, 0x56, 0x41, 0x54, 0x53};
  const auto pageSize = size_t(getpagesize());
  if (prologue.size() > pageSize - add % pageSize ||
      !candidate_reset_matches(add, prologue) ||
      !candidate_reset_matches(0x10112bce3, first) ||
      !candidate_reset_matches(0x10112be0b, second) ||
      !candidate_reset_matches(0x10112c345, tail) ||
      !candidate_reset_matches(0x10112bef4, refresh) ||
      !candidate_reset_matches(0x100d070e0, syllable) ||
      !candidate_reset_matches(0x100a904b0, remove))
    return false;

  std::array<unsigned char, prologue.size()> jump{0xff, 0x25, 0, 0, 0, 0};
  const auto target = reinterpret_cast<uintptr_t>(candidate_reset_scoped_add);
  memcpy(jump.data() + 6, &target, sizeof(target));
  auto *page = reinterpret_cast<void *>(add - add % pageSize);
  if (mprotect(page, pageSize, PROT_READ | PROT_WRITE))
    return false;
  memcpy(reinterpret_cast<void *>(add), jump.data(), jump.size());
  if (mprotect(page, pageSize, PROT_READ | PROT_EXEC)) {
    perror("restore candidate reset code protection");
    _exit(92);
  }
  return true;
}

static bool install_candidate_reset() {
  return install_scoped_candidate_reset() || install_legacy_candidate_reset();
}
#else
static bool install_candidate_reset() { return false; }
#endif
