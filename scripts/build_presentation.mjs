// Run a copy from a build directory with node_modules linked to the Codex runtime.
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {pathToFileURL} from 'node:url';
import {execFileSync} from 'node:child_process';
import {Presentation, PresentationFile} from '@oai/artifact-tool';

const ROOT=process.env.MARKETSCREENER_ROOT || process.cwd();
const runtime=process.env.CODEX_RUNTIME_ROOT || path.join(os.homedir(),'.cache/codex-runtimes/codex-primary-runtime/dependencies');
process.env.RUNTIME_NODE_MODULES ??= path.join(runtime,'node/node_modules');
const PYTHON=path.join(runtime,'python/bin/python3');
const SKILL=process.env.MARKETSCREENER_SLIDES_SKILL || path.join(os.homedir(),'.codex/plugins/cache/openai-primary-runtime/presentations/26.1205.12249/skills/presentations');
const helpers=await import(pathToFileURL(path.join(SKILL,'container_tools/artifact_tool_utils.mjs')));
const slots=await import(pathToFileURL(path.join(SKILL,'container_tools/native_layout_slots.mjs')));
const font=helpers.resolvePresentationFont({fontFamily:'Arial'});
const data=JSON.parse(await fs.readFile(path.join(ROOT,'reports/dataset-summary.json'),'utf8'));
const proof=JSON.parse(await fs.readFile(path.join(ROOT,'reports/participant-1-verification.json'),'utf8'));
const deck=Presentation.create({slideSize:{width:1280,height:720}});
const C={ink:'#152D42',blue:'#236A92',muted:'#506578',light:'#EAF1F5',white:'#FFFFFF',line:'#CCD7DF',red:'#C00000'};
const style=(size,color=C.ink,bold=false)=>({typeface:font,fontSize:`${size}pt`,color,bold,insets:0,verticalAlignment:'top'});
const bodyMaster=deck.masters.add('Body master');
slots.addSlideNumber(bodyMaster,{position:{left:1200,top:667,width:35,height:24},style:style(10,C.muted)});
const body=deck.layouts.add('Body');body.setParentLayoutId(bodyMaster.id);
const titleSlot=slots.defineLayoutSlot(body,{name:'Title',type:'title',index:0,position:{left:70,top:44,width:1140,height:65},style:style(32,C.ink,true)});
const subtitleSlot=slots.defineLayoutSlot(body,{name:'Subtitle',type:'subtitle',index:1,position:{left:70,top:121,width:1140,height:65},style:style(18,C.muted)});
const sourceSlot=slots.defineLayoutSlot(body,{name:'Source',type:'body',index:2,position:{left:70,top:665,width:1090,height:34},style:style(9,C.muted)});
const coverLayout=deck.layouts.add('Academic cover');
const coverTitle=slots.defineLayoutSlot(coverLayout,{name:'Title',type:'title',index:0,position:{left:80,top:172,width:1120,height:100},style:style(46,C.white,true)});
const coverSubtitle=slots.defineLayoutSlot(coverLayout,{name:'Subtitle',type:'subtitle',index:1,position:{left:82,top:300,width:1100,height:100},style:style(28,C.white)});

function text(slide,name,value,x,y,w,h,size=19,color=C.ink,bold=false){
  const shape=slide.shapes.add({name,geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:{style:'solid',fill:'none',width:0}});
  shape.text=value;shape.text.style=style(size,color,bold);return shape;
}
function page(title,subtitle,source,cues,technicalSources=[]){
  const slide=deck.slides.add({layoutId:body.id,background:{fill:C.white}});
  slots.fillLayoutSlot(slide,titleSlot,title);slots.fillLayoutSlot(slide,subtitleSlot,subtitle);slots.fillLayoutSlot(slide,sourceSlot,source);
  slide.speakerNotes.text=helpers.makeSpeakerNotesParagraphs({cues,sources:technicalSources.length?technicalSources:[source]});
  return slide;
}
function table(slide,values,widths,{y=225,height=330,size=18}={}){
  const t=slide.tables.add({rows:values.length,columns:values[0].length,left:70,top:y,width:1140,height,columnWidths:widths,values});
  t.styleOptions={headerRow:true,bandedRows:false};t.borders.assign({style:'solid',fill:C.line,width:1});
  for(let r=0;r<values.length;r++)for(let c=0;c<values[0].length;c++){
    const cell=t.getCell(r,c);cell.fill=r===0?C.ink:C.white;cell.text.style={...style(size,r===0?C.white:C.ink,r===0),insets:10,verticalAlignment:'middle'};
  }
  return t;
}
function review(slide,message){text(slide,'Data issue',`[${message}]`,70,622,1130,32,9,C.red);}

const cover=deck.slides.add({layoutId:coverLayout.id,background:{fill:C.ink}});
slots.fillLayoutSlot(cover,coverTitle,'MarketScreener');
slots.fillLayoutSlot(cover,coverSubtitle,'Направление рынка на 1m');
text(cover,'Draft status','Рабочий черновик, часть 1',82,450,1000,50,21,C.white);
text(cover,'Team','Команда из четырёх участников',82,514,1000,45,18,'#BFD1DE');
const date=text(cover,'Date','9 декабря 2026',82,575,1000,42,17,'#BFD1DE');date.text.italic=true;
cover.speakerNotes.text=helpers.makeSpeakerNotesParagraphs({cues:['Представить задачу направления рынка. Черновик содержит подтверждённые данные и готовую инфраструктуру оценки. Результаты обученной модели будут добавлены после передачи артефактов.'],sources:['Задание кейса, части 1–3. docs/project-report.md']});

let s=page('Три состояния рынка на минутных данных','Выход первой части описывает устойчивое направление','Источник: задание кейса, часть 1',['Объяснить смысл каждого класса. Диагностический отказ сервиса отдельно от NEUTRAL.']);
table(s,[['Код','Класс','Смысл'],['−1','SELL_HOLD','Устойчивое нисходящее состояние'],['0','NEUTRAL','Направление не подтверждено'],['1','BUY_HOLD','Устойчивое восходящее состояние']],[150,310,680],{height:285});
text(s,'Scope','Текущий объём: воспроизводимая модель и сервис на 1m',70,555,1140,55,21,C.blue);

s=page('Датасет содержит 8,18 млн наблюдений','Октябрь 2026, исходные CSV сохраняются без изменений','Источник: независимый аудит и проверка SHA-256',['Сумма строк и число файлов проверены. Один файл соответствует инструменту за сутки.'],['reports/dataset-summary.json','reports/dataset-integrity.json','manifests/dataset-manifest.json']);
table(s,[['Показатель','Значение'],['Минутные наблюдения','8 184 077'],['CSV-файлы','5 698'],['Инструменты','243'],['Доступные дни','26'],['Совпавшие SHA-256','5 698 из 5 698']],[650,490],{height:350,size:19});

s=page('В поставке отсутствуют пять дней','16 и 28–31 октября не представлены файлами','Источник: аудит датасета, октябрь 2026',['Ноль на графике означает отсутствие файлов в поставке. Это не нулевая рыночная активность.'],['reports/dataset-summary.json: daily, missing_dates']);
const days=Array.from({length:31},(_,i)=>String(i+1));
const values=days.map(day=>data.daily[`2026-10-${day.padStart(2,'0')}`]?.files??0);
const chart=s.charts.add('bar',{position:{left:70,top:215,width:1140,height:370},categories:days,
  series:[{name:'Доступные CSV',values,fill:C.blue}],hasLegend:false,barOptions:{direction:'column',gapWidth:45},
  xAxis:{textStyle:{fontSize:'15pt',typeface:font}},
  yAxis:{textStyle:{fontSize:'15pt',typeface:font},majorGridlines:{style:'solid',fill:C.line,width:1}},
  chartFill:C.white,plotAreaFill:C.white,chartLine:{style:'solid',fill:'none',width:0},plotAreaLine:{style:'solid',fill:'none',width:0}});
helpers.applyPresentationChartFont(chart,{fontFamily:font});
text(s,'Axis explanation','День октября; столбцы показывают число доступных CSV',70,590,1140,35,17,C.muted);

s=page('Разрывы и низкую активность учитываем явно','Отсутствующие минуты прерывают входное окно','Источник: независимый аудит 8 184 077 строк',['Нулевой объём и плоские свечи могут пересекаться. Эти доли не являются распределением классов.'],['reports/dataset-summary.json']);
table(s,[['Особенность','Количество','Доля'],['Внутренние пропуски','9 525 минут','—'],['Файлы с внутренними разрывами','1 253','—'],['Свечи с нулевым объёмом','1 497 244','18,29%'],['Одинаковые OHLC','1 764 033','21,55%']],[650,270,220],{height:330,size:18});
text(s,'Interpretation','Классы формируются отдельным генератором разметки',70,585,1140,40,19,C.blue);

s=page('Модель получает 64 закрытые свечи','Шесть числовых колонок и подтверждённое время точек','Источник: внутренний контракт и задание кейса',['Показать, что последний close доступен после окончания минуты. Времена точек нужны для проверки разрывов.'],['schemas/input.schema.json','docs/contracts.md']);
text(s,'Panel heading','Вход',70,225,500,45,24,C.ink,true);
text(s,'Input description','64 последовательные свечи\nrd_value, open, high, low, close, volume\nОдин инструмент и порядок от старых к новым',70,295,540,220,20);
text(s,'Panel heading','Проверки',690,225,500,45,24,C.ink,true);
text(s,'Validation description','Реальные timestamps\nКонечные значения и корректные OHLCV\nЗакрытие последнего бара и свежесть',690,295,520,220,20);
review(s,'Привязка timestamp и отсутствие пересчёта RD требуют проверки на API');

s=page('Разметка использует фиксированный горизонт','Начальный подход согласуется на train и validation','Источник: уточнения руководителя и проектная методика',['Будущее разрешено только для исторической метки. Triple barrier исключён. Порог и устойчивость фиксируются владельцем разметки до test.'],['templates/label-definition.template.json','docs/temporal-validation.md']);
table(s,[['Компонент','Правило'],['Горизонт','Начальный вариант: 10 минут'],['Нейтральная зона','Малые изменения относятся к NEUTRAL'],['Устойчивость','Проверка траектории будущих закрытий'],['Неполное будущее','Исключение с явной причиной']],[380,760],{height:330,size:18});
review(s,'Ожидается зафиксированное определение меток от участника 2');

s=page('Train, validation и test разделены по времени','Единые UTC-границы применяются ко всем инструментам','Источник: протокол временной валидации',['Время прогноза соответствует закрытию бара. Purge использует реальную доступность метки. Первые 10 минут validation/test исключены.'],['configs/split.json','docs/temporal-validation.md']);
table(s,[['Выборка','Дни октября 2026','Назначение'],['Train','1–15','Обучение'],['Validation','17–21','Выбор решения'],['Test','22–27','Независимая оценка']],[270,360,510],{height:260,size:20});
text(s,'Boundary rule','Метка должна стать доступна до конца своей выборки',70,545,1140,52,21,C.blue);

s=page('Качество оцениваем вместе с покрытием','Пропущенные ответы остаются в отчёте','Источник: определения метрик проекта',['Macro F1 на ответах можно улучшить, отвечая реже. Поэтому рядом всегда показываем покрытие и сквозную accuracy.'],['docs/metrics.md','src/marketscreener/evaluation.py']);
text(s,'Panel heading','Классификация',70,230,520,50,24,C.ink,true);
text(s,'Classification metrics','Precision, recall и F1 классов\nMacro F1 и confusion matrix\nСрезы по дням и инструментам',70,305,530,230,20);
text(s,'Panel heading','Покрытие и состояния',690,230,520,50,24,C.ink,true);
text(s,'Coverage metrics','Доля полученных прогнозов\nПропуски как ошибки\nДлительности, переключения и задержка',690,305,520,230,20);

s=page('Сравнение модели ожидает результатов','Для оценки нужны прогнозы модели и двух baseline','Источник: статус передачи артефактов команды',['Таблица намеренно не содержит выдуманных метрик. После передачи заменить ожидающие поля реальной оценкой зафиксированного релиза.'],['docs/participant-1-status.md','docs/final-evaluation.md']);
table(s,[['Вариант','Macro F1','Покрытие','Статус'],['Модель','Ожидается','Ожидается','Нет артефакта'],['Most frequent','Ожидается','Ожидается','Нет прогнозов'],['Правила','Ожидается','Ожидается','Нет прогнозов']],[390,230,240,280],{height:280,size:17});
review(s,'Реальные validation/test-метрики и сравнение пока не получены');

s=page('Сквозной тест связывает модель и получателя','Внутренний контракт готов, реализация сервиса ожидается','Источник: контракт проекта и план интеграции',['Показать готовую проверку входа и границы работы участника 4. Ошибки не создают искусственного сигнала.'],['schemas/input.schema.json','schemas/prediction.schema.json','docs/handoff.md']);
for(const [i,heading,detail] of [[0,'Проверка окна','Валидатор готов'],[1,'Модель и признаки','Ожидается артефакт'],[2,'Тестовый получатель','Ожидается сервис']]){
  const x=70+i*395;
  const box=s.shapes.add({name:`Stage ${i}`,geometry:'rect',position:{left:x,top:270,width:350,height:185},fill:i===0?C.light:C.white,line:{style:'solid',fill:C.line,width:1}});
  text(s,'Panel heading',heading,x+18,300,314,70,20,C.ink,true);
  text(s,`Stage status ${i}`,detail,x+18,390,314,45,18,C.muted);
}
review(s,'Совместимость с внешним API подтверждается после получения его контракта');

s=page('Инфраструктура проверена в чистом CPU окружении','Python 3.12.16, стандартная библиотека','Источник: протокол автоматической проверки участника 1',['Уточнить, что проверен код инфраструктуры, а не ещё отсутствующее обучение. Показать команду reproduce и ожидающий статус full.'],['reports/participant-1-verification.json','README.md']);
text(s,'Verification count',String(proof.tests_passed),70,230,330,160,82,C.blue,true);
text(s,'Verification label','автоматические проверки\nпройдены',70,410,480,100,23);
text(s,'Verification details','Контракты и временные границы\nМетрики и пропущенные ответы\nХеши релиза и повторная оценка',650,245,550,210,22);
text(s,'Full scope','Полный цикл ожидает разметку, модель и сервис',650,500,550,90,20,C.muted);

s=page('Команда передаёт воспроизводимый результат','Имена и фактический вклад дополняются перед защитой','Источник: распределение задач команды',['Тимлид собирает артефакты, запускает независимую оценку и обновляет отчёт. Отрицательное сравнение с baseline тоже сохраняется.'],['docs/handoff.md','docs/participant-1-status.md']);
table(s,[['Участник','Ответственность'],['1','Репозиторий, оценка, сборка сдачи'],['2','Данные и самостоятельная разметка'],['3','Признаки, baseline и обучение'],['4','Сервис и сквозные проверки']],[260,880],{height:320,size:19});
text(s,'Remaining work','Для завершения нужны артефакты модели и реальный сквозной тест',70,580,1140,46,18,C.blue);

const build=path.join(ROOT,'.build/slides');await fs.mkdir(build,{recursive:true});
const finalized=path.join(ROOT,'.build/finalized');await fs.mkdir(finalized,{recursive:true});
const stamp=Date.now();const candidate=path.join(build,`candidate-${stamp}.pptx`);
await(await PresentationFile.exportPptx(deck)).save(candidate);
const annotated=path.join(build,`annotated-${stamp}.pptx`);
execFileSync(PYTHON,[path.join(ROOT,'scripts/annotate_chart_sources.py'),candidate,annotated,font]);
const output=path.join(finalized,`defense-${stamp}.pptx`);
await helpers.finalizePresentation({workspaceDir:ROOT,candidatePath:annotated,finalPath:output,
  pythonExecutable:PYTHON,integrityValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_package_integrity.py'),
  layoutValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_layout_geometry.py'),
  layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry',
    ...[2,3,5,7,8,10,13].flatMap(n=>['--require-native-table-slide',String(n)]),
    ...[6,7,10,11].flatMap(n=>['--require-data-issue-slide',String(n)])],
  requestedContentSlideCount:12,requiredNativeTableOwnerSlides:[2,3,5,7,8,10,13],requiredNativeChartOwnerSlides:[4],
  fontPolicy:{basis:'design',families:[font]},
  verifyArtifactToolImport:true,receiptPath:path.join(build,`validation-${stamp}.json`)});
await fs.mkdir(path.join(ROOT,'deliverables'),{recursive:true});
await fs.copyFile(output,path.join(ROOT,'deliverables/defense-draft.pptx'));
console.log(JSON.stringify({slides:deck.slides.items.length,font,output:'deliverables/defense-draft.pptx'}));
