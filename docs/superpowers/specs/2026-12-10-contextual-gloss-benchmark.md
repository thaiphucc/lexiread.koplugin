# Benchmark chọn nghĩa theo ngữ cảnh

**Đề xuất:** đánh giá gloss cho từ đã được LexiRead chọn, trước khi quyết định có tích hợp WSD vào luồng đọc.

| | |
| --- | --- |
| Trạng thái | Chờ chủ dự án duyệt |
| Đối tượng | Người phát triển LexiRead và reviewer benchmark |
| Phạm vi | Dataset mới khoảng 3.000 occurrence, hai chính sách chọn nghĩa, đánh giá hiệu năng và giai đoạn mở rộng vài nghìn lemma |
| Ngoài phạm vi | Chọn từ nào cần hiện gợi ý, sửa eligibility hay thay hành vi stable |
| Bằng chứng cũ | [Thử nghiệm WSD trước](../../wsd-experiment.md) |

## 1. Mục tiêu và ranh giới

Khi một từ đã được chọn bởi cơ chế hiện tại, tìm gloss ngắn phù hợp với nghĩa của từ trong ngữ cảnh. So sánh chất lượng thực tế với gloss mặc định, chi phí và rủi ro đổi một gloss đúng thành sai. Kết quả có thể là giữ mặc định; không mặc định WSD phải thắng hay được phát hành.

Không sửa logic lựa chọn từ, thứ tự ưu tiên, Known/Hidden, giới hạn hiển thị hoặc số lượt lookup. Khi thử tích hợp, so sánh tập occurrence ID được vẽ với baseline; nếu gloss thay không vừa mà làm thay tập này, giữ gloss mặc định. Chênh lệch tập ID là lỗi, không được giải thích là cải thiện chọn từ. Không dùng mạng trong runtime. Giai đoạn đầu là benchmark và prototype tách biệt; mọi quyết định tích hợp cần được duyệt riêng.

Một **occurrence** là một lần xuất hiện cụ thể của từ với vị trí và ngữ cảnh. Một **lemma** là từ gốc; một lemma có thể có nhiều occurrence và nhiều nghĩa. Mục tiêu giai đoạn đầu là khoảng 3.000 occurrence, không phải 3.000 lemma. Giai đoạn kế tiếp phải mở rộng khả năng hỗ trợ lên vài nghìn lemma và cần nhiều occurrence hơn nữa.

## 2. Cơ sở và lý do thay benchmark

| Bằng chứng | Hệ quả |
| --- | --- |
| [Thử nghiệm trước](../../wsd-experiment.md): final có 240 occurrence, 236 nhãn rõ, chỉ 29 lemma ở holdout. | Không coi accuracy cũ là đại diện cho tất cả các gợi ý khi đọc. |
| `tools/wsd/corpus.py` lọc theo inventory 32 lemma và band tối thiểu; `tools/lesk/build_senses.py` khóa 32 lemma và tối đa bốn nghĩa. | Dataset mới cần mở inventory theo các từ thực sự được chọn, không chỉ tăng số câu của 32 lemma. |
| `tools/wsd/annotate.py` yêu cầu một gold sense ID; `tools/wsd/tune.py` chấm baseline theo nhận xét gloss và gloss thay theo ID. | Đánh giá mức chấp nhận gloss mặc định và gloss thay bằng cùng tiêu chí; hỗ trợ nhiều nghĩa đúng. |
| Báo cáo cũ ghi một câu license trùng pilot; audit sau đó tìm thêm năm context từng được capture trong reserve pilot. | Final mới loại context từng xuất hiện trong mọi tập capture cũ; không sửa số liệu đã đóng băng. Việc capture không chứng minh các context đó từng được gán nhãn. |
| Hash nguồn trong `tools/wsd/score.py` phụ thuộc bytes checkout; runtime LuaJIT/KOReader cũ chưa được khóa đầy đủ. | Khóa source identity, cách chuẩn hóa, runtime và dữ liệu trước benchmark mới; không sửa artifact cũ. |

## 3. Dataset và phân tách

> **Why & What - Mẫu thực tế và mẫu khó**
>
> **What:** Thu thập khoảng 3.000 occurrence, phân biệt mẫu đại diện gợi ý thực sự được hiển thị với tập challenge có nghĩa dễ nhầm, hiếm hoặc khó.
>
> **Why:** Đo riêng trải nghiệm thực tế và khả năng chịu trường hợp khó; tăng số câu trên vài lemma không chứng minh độ phủ từ vựng. Hai tập có thể có tỷ lệ đúng khác nhau.
>
> **Alternatives:** Chỉ lấy từ khó cho phép stress-test nhanh, nhưng không ước lượng được chất lượng luồng gợi ý thông thường. Chỉ lấy mẫu tự nhiên có thể thiếu ca hiếm cần kiểm tra.
>
> **Fallback:** Nếu nguồn hoặc nhãn không đủ chất lượng, báo số thu thập và thiếu hụt; không tạo case kém chất lượng để đạt 3.000.

1. Khóa trước nguồn sách được phép dùng, phiên bản/hash, quy tắc chọn trang, thiết lập hint, tiêu chí lọc, seed, kích thước từng split và reserve. Dùng sách public-domain hoặc được cấp phép phù hợp; giữ sách, đoạn trích và đáp án riêng tư ngoài Git.
2. Với mẫu đại diện, định nghĩa trước quần thể trang, sách và thiết lập được nghiên cứu; lấy mẫu từ các occurrence ID baseline thực sự được vẽ trước mọi lọc riêng cho WSD. Ghi xác suất chọn hoặc trọng số khi dùng quota và dùng chúng cho ước lượng tương ứng. Giữ các ca không trích được context hoặc thiếu candidate để báo coverage và fallback; không suy rộng ngoài quần thể đã chọn hoặc từ mẫu challenge.
3. Với challenge, ghi nhãn và cách lấy mẫu theo lemma, POS, số sense và độ khó khi có bằng chứng; `specialist` không thay thế nhãn hiếm/cổ. Giữ nhóm chưa chắc hoặc thiếu nghĩa, không tự gán nhãn cho đủ nhóm.
4. Khóa development, validation và final trước khi xem dự đoán final. Giữ final ở sách/tác giả chưa dùng để tuning và phân biệt lemma đã thấy với lemma chưa thấy. Loại context capture trong mọi pilot trước và boilerplate; kiểm tra trùng và gần trùng xuyên sách/ấn bản. Ghi và báo mọi loại trừ. Chỉ người gán nhãn được xem final để review; người chọn mô hình không xem context, nhãn hay kết quả final trước khi khóa scorer, inventory, features, ngưỡng và policy.
5. Báo số occurrence, lemma, sách/tác giả, POS, mức độ khó và phân phối theo split; không trộn mẫu đại diện và challenge thành một điểm chung không có trọng số được khai báo. Tỷ lệ split và số lượng từng strata phải được khóa trước khi lấy mẫu; tổng mục tiêu là khoảng 3.000.

## 4. Teacher và kiểm chứng nhãn

> **Why & What - AI teacher có kiểm tra**
>
> **What:** Ưu tiên K3.1 Pro của Bioturing gán nhãn; reviewer 6.2 Sol kiểm tra độc lập ở các lượt đầu, sau đó lấy mẫu ngẫu nhiên theo từng đợt và kiểm tra các ca khó hoặc bất đồng.
>
> **Why:** AI có thể gán nhãn ở quy mô lớn, nhưng hai model đồng ý không chứng minh nghĩa là đúng tuyệt đối. Các ca khó được chọn có chủ đích không thể dùng như mẫu ngẫu nhiên để ước tính sai lệch chung.
>
> **Alternatives:** Chỉ dùng một teacher nhanh hơn nhưng không đo được mức bất đồng; review toàn bộ bằng người đáng tin cậy hơn nhưng không phải quy trình được chọn lúc này.
>
> **Fallback:** Nếu model, quyền truy cập, nguồn dữ liệu hoặc kiểm tra ban đầu không sẵn sàng, dừng bước phụ thuộc và báo khoảng trống. Không âm thầm đổi model hoặc gọi nhãn AI là nhãn người.

- Trước khi review hàng loạt, xác minh model/provider và ghi model ID thực tế, phiên bản nếu có, ngày chạy, prompt/version, nguồn và hash input. Không ghi bí mật, dữ liệu sách hay câu trả lời riêng tư vào Git.
- Teacher xác định nghĩa theo context trước khi nhìn kết quả thuật toán. Sau đó đánh dấu tất cả sense hoặc gloss chấp nhận được, bao gồm baseline; thứ tự các gloss được xáo trộn có seed và ẩn danh tính phương pháp. Cho phép `ambiguous`, `missing_sense` và không đủ context, với lý do.
- Trước khi thấy kết quả teacher, khóa khung gồm toàn bộ case trong từng đợt, seed, kích thước mẫu hoặc xác suất chọn cho QA ngẫu nhiên. Giữ cả case teacher lỗi, abstain hoặc mơ hồ trong khung. Reviewer không thấy prediction hoặc đáp án của teacher trong lượt đánh giá độc lập. Báo riêng bất đồng trước adjudication của mẫu ngẫu nhiên, mẫu khó và kết quả adjudication, cùng giới hạn do cả hai đều là AI.
- Khóa input, nhãn và protocol trước khi đánh giá final. Không đưa câu sách, gold, nhãn theo ca hoặc ngoại lệ vào runtime data hay scoring signatures.

## 5. So sánh công bằng và quyết định

Hai chính sách dùng cùng occurrence, candidate senses, scorer và context:

1. **Confidence + default:** chỉ thay gloss khi đạt điều kiện được chọn trên development; không chắc thì giữ gloss hiện tại.
2. **Top score:** chọn sense có điểm cao nhất ngay cả khi điểm thấp hoặc hòa; có quy tắc tie xác định trước. Nếu không có candidate hoặc không tính được điểm hợp lệ, giữ gloss hiện tại và báo lý do.

Có thêm baseline luôn giữ gloss mặc định. Chọn scorer, vocabulary, features và policy chỉ từ nguồn lexical đã khóa cùng development/validation; khóa toàn bộ trước khi người chọn mô hình được xem final. Không giả định cosine hoặc hybrid thắng. Đánh giá chính sách và scorer khác trên final chỉ khi đã được khóa trước.

Đánh giá mức chấp nhận của chính xác từng gloss có thể hiển thị, gồm baseline và mọi candidate, theo cùng tiêu chí và cho phép nhiều gloss đúng. Mẫu số paired được đăng ký trước và giống nhau cho cả ba nhánh; case `missing_sense` vẫn được tính khi các gloss được phát ra có verdict, còn case không thể đánh giá được thì báo riêng cho cả ba. Mọi gloss chưa được đánh giá phải làm case đó trở thành chưa đánh giá được trên cả ba nhánh, không loại riêng phương pháp bất lợi.

Áp cùng giới hạn 12 scoring/trang và cùng quy tắc chọn theo thứ tự baseline cho cả hai policy ở phép đo chất lượng lẫn hiệu năng. Các occurrence vượt giới hạn giữ mặc định và được tính là fallback; kết quả không giới hạn, nếu có, chỉ là phân tích bổ sung.

Báo riêng theo mẫu đại diện và challenge: accuracy sau fallback, số lần thay, tỷ lệ gloss thay chấp nhận được, baseline sai thành đúng, đúng thành sai, đổi vẫn sai, độ phủ và fallback theo lý do. Báo `missing_sense`, `ambiguous` và missing context với mẫu số rõ ràng; không coi chúng là thành công hoặc âm thầm bỏ khỏi báo cáo. Báo cả occurrence-weighted và theo lemma/sách, cùng bất định phù hợp với nhóm phụ thuộc theo sách và lemma. Các ca không có verdict baseline vẫn phải được đếm riêng.

Không đặt trước ngưỡng 90% hoặc 95%; đo rồi trình bày trade-off trước khi chọn chính sách. Quyết định triển khai không được dựa trên một điểm accuracy hay p-value đơn lẻ.

## 6. Hiệu năng và tính tái lập

- Giữ ngân sách thử nghiệm trước: dữ liệu nghĩa tối đa 128 KiB, Lua heap tăng thêm sau GC tối đa 512 KiB và mục tiêu p95 tăng thêm không quá 2 ms/trang trên thiết bị mục tiêu, tối đa 12 lần scoring/trang. Không nới ngân sách để một phương pháp đạt.
- Khi khả thi, thử môi trường mô phỏng CPU/ISA của Kindle Paperwhite 5 và một mẫu Kobo được xác định cụ thể, với KOReader/LuaJIT và cùng workload. Khóa và ghi model CPU/ISA, runtime/ABI, phiên bản emulator, host, input, layout và lệnh chạy. Kiểm tra tính phù hợp trước khi dùng kết quả; nếu không tạo được môi trường, báo chưa kiểm thử.
- Tách cold load, context extraction, scoring, cache, heap và công việc trang; đo baseline và candidate cùng input, A/B xen kẽ, p50/p95/p99, overflow và trang dày. Phép đo phải bao gồm chuẩn bị lần đầu và chỉ trích xuất các occurrence thực sự được phép xử lý. Dùng baseline bộ nhớ tương ứng và ghi object của harness.
- Không suy số đo giả lập hay desktop thành độ trễ thực của e-reader. Kết quả thiết bị thật là bằng chứng riêng; không tuyên bố đạt mục tiêu trên thiết bị nếu chưa đo.
- Trước lần freeze mới, dùng danh tính source ổn định qua LF/CRLF, xác minh source tree khớp commit và khóa hash/runtime. Ràng buộc mỗi prediction với method, input và bytes; không sửa cấu hình, corpus hoặc kết quả final cũ.

## 7. Giai đoạn mở rộng vài nghìn lemma

Sau giai đoạn khoảng 3.000 occurrence, mở rộng inventory offline lên vài nghìn lemma khác nhau, với nhiều occurrence hơn để kiểm tra chúng. Báo số lemma khác nhau có occurrence hợp lệ, nằm trong holdout, đánh giá được và có candidate sense; tách số đó khỏi số lemma trong inventory offline và subset trên thiết bị. Theo dõi số occurrence được gán nhãn, tỷ lệ thiếu sense, độ đúng và phân bố theo sách/lemma. Không coi thêm câu trên 32 lemma cũ là đã hoàn thành mục tiêu này.

Đánh giá chi phí gán nhãn, bản quyền và footprint của các lựa chọn biểu diễn; có thể cần phân mảnh, nén hoặc lựa chọn subset trên thiết bị. Giữ nguyên ngân sách và benchmark representative/challenge. Một inventory lớn offline không tự chứng minh toàn bộ nó có thể chạy trên e-reader; phải đo subset và coverage thực tế trước khi đề xuất tích hợp.

## 8. Tiêu chí bàn giao

1. Có corpus mới khoảng 3.000 occurrence hoặc báo deficit và nguyên nhân; mỗi split/stratum có provenance, target bytes, nhãn và trạng thái đầy đủ. Final không dùng lại context từng capture trước.
2. Kiểm chứng khả dụng teacher/reviewer và báo kết quả reviewer ở đợt đầu, mẫu ngẫu nhiên các đợt sau, ca khó, bất đồng và giới hạn AI-only.
3. Có kết quả ba đường baseline, confidence + default và top score trên cùng case; chấm gloss đối xứng và báo mọi mẫu số, risk/coverage cùng phân tích theo nhóm.
4. Có lệnh tái lập, source/runtime identities, log và số đo môi trường đã chạy; thiếu emulator hoặc thiết bị thật được ghi là chưa kiểm thử.
5. Có kế hoạch và kết quả giai đoạn mở rộng vài nghìn lemma, gồm coverage và tài nguyên; không thay thế bằng vài nghìn occurrence trên inventory nhỏ.
6. Không sửa chức năng chọn từ, không merge hay release, và không tích hợp stable cho đến khi có quyết định riêng.

## 9. Câu hỏi cần khóa trước khi lấy mẫu

- **Người thực hiện:** chốt source corpus, kích thước mỗi split/stratum và ngân sách provider sau khi kiểm tra tính khả dụng; trình chủ dự án duyệt trước khi thu thập hoặc gửi nội dung.
- **Người thực hiện:** xác minh môi trường mô phỏng PPW5/Kobo và runtime hợp lệ; báo điều kiện chạy và thiếu hụt trước khi dùng làm bằng chứng hiệu năng.
- **Chủ dự án:** chọn chính sách và tiêu chí tích hợp sau khi xem các số liệu, không dựa vào ngưỡng được đặt sẵn.
