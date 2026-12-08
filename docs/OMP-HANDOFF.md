# Prompt bàn giao LexiRead cho OMP

Bạn tiếp quản **LexiRead**, một plugin Lua cho KOReader đang được xây trong repo **%USERPROFILE%\OneDrive\Documents\ChatGPT\dict** trên Windows. Hãy đọc file này như yêu cầu tiếp tục triển khai. Người dùng đã chốt hướng sản phẩm và muốn có bản kiểm thử trên Windows trước khi đưa lên thiết bị thật. Ưu tiên sửa và kiểm chứng phần hiện có. Hãy giữ nguyên các thay đổi hữu ích đang có trong repo.

## Trạng thái sau lượt OMP 08/12/2026

Các bảng "kết quả đã tận mắt kiểm tra" bên dưới là ảnh chụp lịch sử tại lúc bàn giao; trạng thái hiện tại là:

- **ZenOS tap đã sửa.** Nguyên nhân không phải hit-test hay thứ tự zone: `highlight_menu.lua` của ZenOS 4.4.1 nuốt mọi tap trong 600 ms sau khi nhấc tay khỏi một hold. `lexiread/compat.lua` bọc `ReaderUI.handleEvent` và chỉ chuyển tiếp tap trúng gợi ý/từ đã vẽ; tap ngoài vùng đó vẫn đi qua guard của ZenOS. Probe ZenOS chạy trong cửa sổ 600 ms và qua cả gợi ý trên, dưới, từ đánh dấu, second EPUB.
- **Từ điển Anh–Anh thật đã tải và kiểm.** `en-en` của `koreader-dicts` v1.3.0 (WordNet 3.0 + Wiktionary, CC-BY-SA-4.0, SHA-256 `142327…ab3c`) được tải bằng `tools/fetch_dictionary.py`, không nằm trong ZIP. Ma trận 5 nguồn qua `tests/windows.sh dictionaries`; parser ưu tiên headword khớp chính xác nên `ostensibly` không còn lấy nhầm `ostensible`. Xem `docs/dictionaries.md`.
- **Parser và bố cục hint đã sửa.** Bỏ qua phiên âm/etymology/POS, ưu tiên nghĩa sau dấu em-dash, cắt hint theo từ cho vừa bề rộng, và đặt hint dưới dấu gạch thay vì đè lên nó. `probe stock en-en` qua.
- **UX/IA đã redesign và chụp lại.** Root menu content-first với `Review [n due]`, `My words [n]`, `This book's lookups`, `Word Wise [On/Off/Set up]`, `History and data`; settings dùng `text_func` vì TouchMenu bỏ qua `mandatory`. Profile là một sheet, status Learning/Known/Hidden, Hide có confirm, Review có progress/interval/guard, This book là report read-only. Ảnh `01-dictionary` … `12-word-wise-menu`. Xem `docs/redesign.md` và `docs/hci/`.
- **Sách thật và nhiều từ điển.** Alice + Sherlock (Project Gutenberg, hash pin) chạy 20 từ × 3 từ điển + 9 inflected form = **69 checks**, cùng native real-book probe trên stock/ZenOS/SimpleUI. Xem `docs/real-books.md`.
- **Bản thử v0.4.0 đã đóng gói.** `dist/lexiread.koplugin.zip` có 16 file (thêm `navigation.lua`, `schedule.lua`), chỉ thư mục `lexiread.koplugin/`, SHA-256 `55d603a0…ee9b`; native probe stock + ZenOS chạy từ chính ZIP đã giải nén. `koplugin-skill` validator: 0 error, 0 warning (luajit/luacheck không có trên Windows nên static syntax/lint bỏ qua, đã bù bằng LuaJIT unit suite trong WSL).
- **Chưa kiểm máy E Ink thật**, chưa công bố release. Bước tiếp theo là kiểm ZIP trên thiết bị thật.

## Bắt đầu từ trạng thái đang có

- Tại lúc bàn giao ngày 08/12/2026, repo Git ở nhánh **master**, chưa có commit và chưa có remote. Mã nguồn, test và tài liệu đều là file mới chưa được stage. Dùng **git status --short --branch** và **rg --files** để xác nhận. Đừng dùng một lệnh Git chỉ xem diff của file đã track để kết luận repo trống.
- Đọc chỉ dẫn **AGENTS.md** nếu có ở repo hoặc thư mục cha. Người dùng muốn được giải thích ý tưởng cốt lõi của hệ thống. Nếu chính họ gửi prompt tiếng Anh sai ngữ pháp hoặc thiếu tự nhiên, bắt đầu trả lời bằng câu đã sửa trong dấu ngoặc kép, rồi thêm một bản tự nhiên hơn nếu cần, mỗi bản trong dấu ngoặc kép và không gắn nhãn. Người dùng đang trao đổi chủ yếu bằng tiếng Việt.
- Xem [quyết định sản phẩm](product.md), [hướng dẫn kiểm thử Windows](windows-testing.md) và [README](../README.md). Bản mô tả gốc, nếu cần tra cứu, nằm tại **%USERPROFILE%\.codex\attachments\2d3df2fa-3205-4ad5-b601-69886c122e93\Pasted text.txt**. Yêu cầu được chốt sau đó trong file này ưu tiên hơn các đề xuất cũ của bản mô tả.
- Các agent phụ trước đó đã dừng. Tại lần kiểm tra cuối, **dist/lexiread.koplugin.zip** chưa tồn tại. Không có phát hành công khai, không có kết quả benchmark thiết bị E Ink và chưa chạy GitHub Actions. Có thể còn cửa sổ KOReader stock của một phiên thử cũ đang mở trong WSLg. Hãy nhận diện đúng phiên trước khi thao tác.

## Sản phẩm đã chốt với người dùng

Tình huống chính là **đọc sách tiếng Anh, tra mãi một từ nhưng gặp lại vẫn quên**. LexiRead phải hỗ trợ ngay trên trang đọc. Flashcard là một chức năng có thật của sản phẩm và có trang riêng.

1. **Đếm xuyên sách.** Mỗi yêu cầu chủ động mở định nghĩa đầy đủ từ trang đọc tính một lượt, dù nhấn giữ từ hay chạm gợi ý/gạch chân. Tự hiện gợi ý, chuyển mục từ điển trong cùng popup, tra từ từ màn hình ôn và các lượt tìm không xuất phát từ trang đọc không làm tăng bộ đếm đọc. Ngưỡng mặc định là 3 và chỉnh được. Lịch sử KOReader trước khi cài được tính vào ngưỡng. Hồ sơ của từ phải cho xem sách và câu quanh từng lượt tra khi có dữ liệu.
2. **Word Wise ngay trên trang.** Từ đạt ngưỡng hiện nghĩa ngắn **Anh–Anh** phía trên hoặc dưới theo cài đặt. Gạch chân/đánh dấu có công tắc riêng. Dùng nghĩa mặc định của từ điển ưu tiên cho từ đa nghĩa. Bản đầu lấy gloss đầu tiên hợp lệ, chưa có bộ chọn nghĩa theo ngữ cảnh. Khi chật chỗ, được phép bỏ gợi ý tại vị trí đó để giữ nội dung và bố cục trang. Nguyên tắc này cũng áp dụng trên E Ink.
3. **I already know this word** là nút trực tiếp dưới phần từ điển trong popup. Nó tắt gợi ý và gạch chân của từ trên mọi sách. Tra chủ động lại có thể bật hỗ trợ trở lại. Cài đặt này mặc định bật và có thể tắt. Vẫn ghi nhận lượt tra hợp lệ khi cài đặt tắt.
4. **Ôn tập tự động.** Tạo một flashcard recognition khi từ đủ ngưỡng và có định nghĩa Anh–Anh. Có trang **Review** riêng. Hiện dùng FSRS-6, giới hạn mặc định 20 thẻ mới mỗi ngày. Giữ lịch ôn khi chỉnh cài đặt hiển thị.
5. **Thống kê This book.** Hiện tổng lượt tra, số từ khác nhau, từ tra lặp, lượt tra theo chương khi có ngữ cảnh và từ đã đánh dấu thuộc rồi phải tra lại. Những số liệu này đo hành vi tra từ. Đừng coi lượt tra giảm là bằng chứng trực tiếp rằng người dùng đã thuộc từ.
6. **Tương thích giao diện.** Mục tiêu chính là cùng luồng đọc, popup, nút đã thuộc và thống kê trên KOReader stock, ZenOS và SimpleUI. Kiểm thử **ba profile riêng** vì ZenOS và SimpleUI xung đột khi bật đồng thời. Thẻ hoặc phím tắt trên màn hình chính của hai plugin là mục tiêu sau.
7. **Từ điển thực và UX.** Người dùng xác nhận họ **không có sẵn Shorter Oxford hay Longman** và muốn agent chủ động tải các bộ **Anh–Anh phổ biến** để thử. Họ nêu Shorter Oxford, Longman và GNU làm ví dụ. Tìm bản tải nguồn hợp lệ hoặc dữ liệu được cấp phép, chọn thêm nguồn mở có thật nếu bản Oxford/Longman phù hợp không có. Ghi rõ chính xác bản nào đã thử. Đừng gán kết quả của bộ HTML mô phỏng cho Shorter Oxford hay Longman. Dùng Ask Matt hoặc skill UX phù hợp để rà việc đặt các nút dựa trên ảnh chụp giao diện thật.
8. **Ràng buộc.** Hoàn toàn offline lúc chạy, dùng StarDict đã cài, không server kể cả localhost, không API, AI, telemetry, tài khoản hay patch lên KOReader core. Không sửa sách gốc hay tạo KOReader annotations để vẽ gợi ý. Bản code hiện chỉ hỗ trợ overlay cho **EPUB phân trang một trang**, là giới hạn cần công bố cho bản thử. Trình đếm và thư viện có phạm vi rộng hơn overlay.

## Mã đã làm

| File | Trách nhiệm |
| --- | --- |
| **lexiread.koplugin/main.lua** | Tích hợp KOReader. Bọc phương thức trên instance của ReaderDictionary, ghi nhận lượt tra, gắn hai nút popup, quản lý touch zone chạm gợi ý, menu, dữ liệu và batch tra local. Dùng phương thức có thật từ upstream 2026.07.1. |
| **lexiread/lookup.lua**, **words.lua**, **history.lua** | Phân biệt lượt tra khi đọc, lấy câu/chương/locator bằng API selection. Chuẩn hóa exact form và chữ hoa/thường ASCII. Parse cú pháp serialized LookupHistoryEntry theo dạng dữ liệu, không loadfile hay thực thi file nhập. Import một lần theo mốc cài đặt. |
| **lexiread/store.lua** | SQLite riêng, lưu từng lookup event và thống kê dẫn xuất, migration v1 → v2, trạng thái known/ignored, definition cache theo nguồn, tạo thẻ idempotent, lịch ôn và review log. Native SQLite trả integer dưới dạng LuaJIT cdata nên đã chuyển kết quả truy vấn sang Lua number cho UI. Trigger chứa dấu chấm phẩy phải chạy như một prepared statement vì conn:exec của binding tách chuỗi theo dấu đó. |
| **lexiread/overlay.lua** | Vẽ qua ReaderView.registerViewModule, tìm vị trí từ từ CRE XPointer và framebuffer, kiểm tra chỗ trống, tránh footer và gợi ý khác, cache theo trang, hit-test gợi ý và từ được đánh dấu. Tránh gọi getTextFromXPointers trong paint vì dù truyền false, phía CRE vẫn có thể xóa selection hiện tại. Không làm I/O trong paint. |
| **lexiread/definitions.lua** | Rút gloss tiếng Anh từ kết quả StarDict đã chọn, bóc thẻ HTML và xử lý một số cấu trúc GCIDE/WordNet. Đây là phần cần làm chắc hơn nhất khi thử nhiều từ điển. |
| **lexiread/compat.lua** | Adapter nhỏ cho ZenOS 4.4.1. Chỉ phân loại hai button ID LexiRead như companion actions trong module lọc nút của ZenOS, không sửa cài đặt người dùng hoặc file của ZenOS. Có thể tháo và thay bằng đường tích hợp upstream ổn định hơn nếu phát hiện. |
| **lexiread/library.lua**, **bookstats.lua**, **review.lua**, **fsrs.lua** | Widget native cho thư viện, hồ sơ, timeline, This book và review. FSRS-6 dùng trọng số công bố, mục tiêu 90%, quy đổi lịch ngày. Rating Again có bước ôn lại cục bộ sau 10 phút. |
| **tests/** | Test LuaJIT, test DB với binding thật, fixture EPUB/StarDict, script WSL và native probe. Probe là user patch chỉ bật trong profile test khi có cờ môi trường. |
| **tools/package.py**, **.github/workflows/check.yml** | Đóng ZIP tái lập, kiểm version tag, CI chạy trên Linux KOReader pin version, workflow tạo draft GitHub release khi có tag. Chưa chạy workflow trên remote. |

Các file trong bảng có tiền tố **lexiread/** nằm dưới **lexiread.koplugin/**. Có hai lỗi tích hợp native đã được sửa. **DictQuickLookup** gọi text_func của nút mà không truyền popup, nên main bind closure theo popup được tạo. **ffi/util.template** không nhận cdata, nên Store chuyển số sang Lua number tại biên truy vấn.

## Môi trường Windows và cách chạy lại

- Đã cài **Ubuntu 24.04 LTS / WSL2** riêng tên **LexiRead-Test**, GUI chạy qua **WSLg** và đã xác nhận X11 display. User Linux là **lexiread**. Dùng distro này, tránh **docker-desktop**. Installed runtime ở **/home/lexiread/lexiread-test/install/lib/koreader**. Dữ liệu test ở **/home/lexiread/lexiread-test/profiles**, KO_HOME riêng theo profile. Công cụ **xdotool**, **ImageMagick**, **dict-gcide**, **dict-wn** đã được cài trong distro test. Dịch vụ dictd đi kèm đã được tắt, dữ liệu đọc trực tiếp từ file.
- **.lexiread-local/** bị Git ignore. Nó đang chứa các tài liệu tham chiếu Lua upstream, LuaJIT qua Lupa trên Windows, runtime KOReader tarball, hai ZIP ZenOS/SimpleUI, fixture và log/ảnh từng native run. Bộ test ưu tiên dùng bản LuaJIT có sẵn trong chính KOReader ở WSL.
- KOReader **v2026.07.1**, Linux x86-64, SHA256 **299aadb28147a25e9432ced1214ea444a4184393b5ae97cf42402c8a61b1a1b0**. Có thêm [asset chính thức](https://github.com/koreader/koreader/releases/tag/v2026.07.1) và [koreader-base được pin](https://github.com/koreader/koreader-base/tree/6e4bc81af4e04f78d81677a323a780a71b29702a).
- [ZenOS 4.4.1](https://github.com/xZenLabs/zen-os/releases/tag/v4.4.1) và [SimpleUI 3.1.1](https://github.com/doctorhetfield-cmd/simpleui.koplugin/releases/tag/3.1.1) đã tải, xác minh SHA256 theo release và lưu lần lượt ở **.lexiread-local/zenos.koplugin.zip** và **.lexiread-local/simpleui.koplugin.zip**. Runner tắt onboarding trong profile test mới bằng cài đặt riêng của profile.
- Trên Windows, nhập lệnh WSL với **script file** như bên dưới. WSL/PowerShell trong phiên trước làm hỏng cách truyền dấu nháy và biến của các lệnh **bash -lc** inline. Sandbox mặc định trả **Wsl/E_ACCESSDENIED** khi gọi WSL. Các lệnh đã chạy thành công sau khi dùng quyền nâng cao có phạm vi, nêu rõ distro/test được yêu cầu.

~~~powershell
# Từ thư mục repo
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh test
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- python3 tests/make_fixtures.py .lexiread-local/fixtures --dictd-directory /usr/share/dictd
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh dictionaries
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe stock
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe zenos
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe simpleui

# Các lần thử thêm, mỗi lần dùng một profile disposable mới
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe stock gcide
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe stock wordnet
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh probe stock html

# Mở giao diện cho người dùng test thủ công khi bản thử đã sẵn sàng
wsl -d LexiRead-Test -u lexiread --cd (Get-Location).Path -- bash tests/windows.sh launch stock first
~~~

## Kết quả đã tận mắt kiểm tra

| Mức | Kết quả đã có |
| --- | --- |
| **Unit / integration với runtime KOReader thật** | Bộ **tracker, overlay, store, fsrs** từng chạy xanh qua WSL. FSRS có 16 reference vectors và 2 trường hợp đầu vào sai. Store có test migration và rollback, số liệu xuyên sách, ngày học, thẻ trùng và grade cũ. Đã có sửa mã sau lượt chạy xanh, phải chạy lại trước khi kết luận. |
| **Nguồn Anh–Anh thực** | StarDict sdcv thật đã tra thành công 3 từ **conundrum**, **ostensibly**, **ubiquitous** qua 4 bộ. Hai bộ là sample trích từ **GNU GCIDE** và **Princeton WordNet** của Ubuntu, hai bộ còn lại là fixture plain text và HTML tự tạo. Parser ban đầu trả tiêu đề/phiên âm cho GNU và ghép headword với nghĩa HTML. Đã sửa các trường hợp mẫu, nhưng bài kiểm chưa đủ để công nhận tương thích mọi từ điển. |
| **Stock KOReader** | Probe **.lexiread-local/ux/stock-probe.8iERzXem/probe.log** đã qua luồng nhấn giữ, popup, đánh dấu thuộc, hai giá trị reactivation, gợi ý và chạm gợi ý/từ được đánh dấu. Probe đó là phiên bản test trước khi thêm assert dưới từ và xuyên EPUB. |
| **SimpleUI** | **.lexiread-local/ux/simpleui-probe.sAMTnEpY/probe.log** đã qua cả test mở rộng. Có gợi ý trên và dưới từ, chạm mở popup, rồi chuyển từ first.epub sang second.epub vẫn có count, hint và context. |
| **ZenOS** | Lượt đầu thiếu hai nút do ZenOS lọc nút plugin ngoài. Adapter hiện có đã xử lý phần này. **.lexiread-local/ux/zenos-probe.HUX4qMoB/probe.log** đã qua nhấn giữ, popup, mark known, resume thủ công/tự động và vẽ gợi ý. Thất bại ở **tap trên Word Wise**. Popup không mở và count không tăng. |
| **Các lượt stock thử nguồn khác** | Ba log gần nhất nằm trong **stock-probe.9HtTWx89**, **stock-probe.qyKI1DkW**, **stock-probe.9Av2VAQs**. Hai lượt vẽ và chạm được gợi ý trên nhưng không vẽ được dưới. Một lượt chưa thấy gợi ý trên khi từ được bật lại. Chưa phân biệt dứt điểm lỗi bố cục với chủ ý bỏ hint khi thiếu chỗ. |
| **Ảnh UX** | Trong những thư mục probe tương ứng có **01-dictionary.png**, **02-word-profile.png**, **03-word-wise.png**, và khi chạy tới có **04-word-wise-below.png**, **05-second-book.png** hoặc **00-failure.png**. Đã trực tiếp xem ba ảnh stock tại **stock-probe.8iERzXem**. Hai nút popup rõ nhưng chiếm hai dòng, ưu tiên một dòng đầy chiều rộng cho **I already know this word** trên màn nhỏ. Sau đó đã đổi nhãn count thành **Lookups: n · Details**, đưa lịch sử lên hành động đầu trong hồ sơ, gộp thiết lập vào **Reading assistance** và **Dictionaries and history**. Hãy xem ảnh cuối sau khi chạy lại. |

Popup KOReader sắp theo thứ tự từ điển native. Nếu popup đang hiện GNU nhưng Word Wise đang dùng bộ đã chọn khác, hai nguồn có thể khác nhau một cách hợp lệ. Bài test cần kiểm tên nguồn trong danh sách kết quả thay vì nhìn mỗi nhan đề popup. Có thể cải thiện UX bằng cách cho thấy nguồn gợi ý ở nơi phù hợp sau khi xem ảnh.

## Việc tiếp theo, theo thứ tự ưu tiên

### 1. Sửa ZenOS chạm gợi ý

- Lặp lại native probe với profile ZenOS. Kiểm thứ tự touch zone thực tế, vùng bị ZenOS override, widget đang nhận gesture và offset màn hình. **main.lua** hiện đăng ký touch zone **lexiread_lookup** với các ID override của KOReader stock. **Overlay:hit** trả screened box và XPointer sau khi vẽ. So sánh handler gọi trực tiếp với đi qua **UIManager:sendEvent** để phân biệt lỗi hit-test với lỗi ưu tiên/vòng đời zone. Thêm override phù hợp có phạm vi hoặc đăng ký đúng thời điểm sau ZenOS. Đừng đè thao tác link, menu hoặc lật trang ngoài vùng đã render.
- Phần popup đã thông qua adapter. Trong ZenOS nguyên bản, tùy chọn **Highlight / Lookup → Lookup → Show other items** bật các nút không được nhận diện. Đây là đường kiểm chứng và phương án tương thích nếu thay đổi upstream. Không sửa thầm cấu hình ZenOS cá nhân. Xem [mã bộ lọc popup ZenOS](https://github.com/xZenLabs/zen-os/blob/main/modules/reader/patches/dict_quick_lookup.lua).

### 2. Tải và kiểm nhiều bộ Anh–Anh, sửa parser dựa trên dữ liệu

- Biết rõ người dùng muốn tự tải, không đợi họ cung cấp file. Bắt đầu với [KOReader Dictionary support](https://github.com/koreader/koreader/wiki/Dictionary-support), [en-en của koreader-dicts](https://danielgregorini.github.io/koreader-dicts/en/en-en/) dựa trên WordNet/Wiktionary, và các gói Wiktionary StarDict nguồn mở có nguồn xác minh. Tra nguồn phát hành hợp lệ của Shorter Oxford/Longman. Đừng mua gói hoặc lưu bản sao thương mại từ một nguồn không rõ quyền phân phối. Tránh đưa bất kỳ dataset tải về nào vào ZIP plugin. Ghi tên edition, định dạng, nguồn, từ mẫu và kết quả theo từng bộ. Nguồn mở bổ sung hiện **chưa tải** do phiên trước bị ngắt khi bắt đầu tra cứu.
- **Lỗi review P1 trong definitions.lua.** Hàm đang lấy kết quả đầu tiên cùng tên dictionary mà chưa kiểm **result.word**. KOReader có thể trộn fuzzy và biến tố trong kết quả. Chỉ cache nếu khớp headword chuẩn hóa, hoặc có quy tắc alias/biến tố cụ thể được kiểm chứng. Tạo test âm với nghĩa của từ lân cận. Trong batch **prepareDefinitions** hiện gửi **row.label** exact. Kiểm chữ hoa/thường và dùng key canonical hoặc chuỗi fallback có alignment kết quả theo từng từ.
- **Lỗi review P1 về cấu trúc nghĩa.** Với sample GNU, các từ **bank**, **light**, **review**, **set**, **word** có thể nhận phần từ nguyên, POS hoặc chữ viết tắt thay vì gloss. GCIDE có tiêu đề/từ nguyên trải qua nhiều dòng. Với HTML nhiều span, POS/IPA có thể dính vào nghĩa. Tách container hoặc class của phần gloss trước khi strip HTML khi có căn cứ từ dữ liệu. Thêm trường hợp số nghĩa, nối dòng, dấu ngoặc, IPA, ví dụ dài, nhiều nguồn, no-result và chữ hoa. **tests/dictionaries.lua** hiện mới kiểm kết quả khác rỗng và không còn markup. Hãy thêm assert về nghĩa kỳ vọng trên một mẫu nhỏ của từng nguồn đã thử.
- Hiện từ điển Anh–Anh dùng **một nguồn do người dùng chọn** cho hint/flashcard. KOReader vẫn hiện các từ điển đã bật trong popup. Không dùng dịch Anh–Việt. Đừng gắn nhãn gloss đầu tiên là “nghĩa phổ biến nhất” nếu nguồn không cung cấp tần suất.

### 3. Phân biệt fallback bố cục với lỗi Word Wise

- Unit test đã có cả trên/dưới. Dùng fixture chắc chắn dư line spacing cho test native bắt buộc phải vẽ. Thêm một fixture cố ý chật và kiểm có thể bỏ hint mà vẫn giữ mark tùy cài đặt. Kiểm vị trí và khả năng chạm trên cả hai cấu hình, ở hai EPUB và ít nhất viewport 600×800. Đừng sửa test bằng cách bỏ assertion khi gợi ý không hiện dù có chỗ.
- Kiểm tra giới hạn độ dài, kích cỡ font, khoảng cách giữa chữ và hint, màn tối, font lớn và thay viewport. Gợi ý ngắn cần cắt theo chữ/từ hợp lệ thay vì ép rộng tràn sang từ khác. Đo thời gian paint với và không có LexiRead trên Windows nếu còn thời gian. E Ink, pin và ghosting vẫn cần kiểm máy thật.

### 4. Hoàn thiện luồng, đối chiếu UX và đóng gói

- **Lỗi review P2.** Khi bật lại từ thủ công ở **library.lua**, cập nhật status và overlay rồi gọi **createCards(key)** nếu vừa chuyển sang tracked. Nếu lần chạm ngưỡng xảy ra trong lúc known và tắt tự bật lại, thẻ có thể đã bị bỏ qua. Kiểm cả trường hợp đã có định nghĩa cache và chưa có định nghĩa.
- Mở thật và chụp theo luồng **trang đọc → popup → hồ sơ/timeline → This book → Review**. Chú ý nút dễ chạm, không cắt nhãn trên màn nhỏ, xem được ngữ cảnh nhanh, không giấu hành động **I already know this word** trong menu sâu. Mở ảnh và xem trước khi kết luận. Giữ native widget và không đổi diện mạo toàn bộ KOReader.
- Kiểm rõ **Review** và **This book** trong KOReader thật. Review có test model và widget harness từ agent trước. Store stats đã có test DB. Chưa có bằng chứng chạy hết hai màn hình trên GUI native. Giữ trường hợp import hai lần, kiểm mốc cài đặt, danh sách theo sách/chương và known rồi tra lại.
- Chạy lại toàn bộ test, ma trận ba profile, ma trận từ điển và kiểm ZIP. Tạo hiện vật từ **python tools/package.py --tag v0.3.0** và kiểm giải nén chỉ có thư mục **lexiread.koplugin/** với đúng mã, metadata, giấy phép. Có thể sửa README/test guide cho khớp kết quả. Nếu test vẫn có lỗi, báo chính xác lỗi và bản nào bị, ghi log/ảnh tương ứng.
- Mở bản thử WSLg trong một profile riêng để người dùng tự chạm thử khi ba profile ổn. Chỉ tiến tới kiểm máy đọc sách khi người dùng đã kiểm Windows. Không tự công bố GitHub release hoặc tuyên bố đã có trên catalog. Workflow hiện chỉ chuẩn bị draft từ tag sau kiểm tra.

## Kỹ năng gợi ý cho OMP

- **ask-matt** để chọn luồng làm. **grill-me / grilling** chỉ khi vướng quyết định UX lớn thật sự chưa được chốt. Yêu cầu cốt lõi đã được người dùng xác nhận nên không hỏi lại.
- **diagnosing-bugs** cho lỗi ZenOS gesture và hint rơi do bố cục. Dùng log/probe làm vòng phản hồi ngắn.
- **product-design:audit** hoặc skill UX tương đương cho việc bố trí nút. Dùng ảnh chụp từ các profile KOReader thật.
- **grounding-before-coding / source-driven-development** khi động tới API của KOReader, ZenOS, SimpleUI hoặc lookup của StarDict. Kiểm mã đúng version trước khi gọi API.
- **testing-changes** và **verification-before-completion** để xác minh riêng logic, GUI và artifact. Dùng báo cáo review trong file này như danh sách giả thuyết đã có bằng chứng, sau đó xác nhận lại bằng code và test mới.
