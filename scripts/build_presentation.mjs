// Run from .build with node_modules linked to the bundled authoring runtime.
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
const summary=JSON.parse(await fs.readFile(path.join(ROOT,'reports/final-summary.json'),'utf8'));
const val=summary.validation, test=summary.test;
const n=value=>Number(value).toLocaleString('ru-RU');
const f=value=>Number(value).toFixed(4).replace('.',',');
const pct=value=>(100*value).toFixed(1).replace('.',',')+'%';
const deck=Presentation.create({slideSize:{width:1280,height:720}});
const C={ink:'#152D42',blue:'#236A92',muted:'#506578',light:'#EAF1F5',white:'#FFFFFF',line:'#CCD7DF',green:'#087865'};
const style=(size,color=C.ink,bold=false)=>({typeface:font,fontSize:`${size}pt`,color,bold,insets:0,verticalAlignment:'top'});
const master=deck.masters.add('Body master');
slots.addSlideNumber(master,{position:{left:1200,top:667,width:35,height:24},style:style(10,C.muted)});
const body=deck.layouts.add('Body');body.setParentLayoutId(master.id);
const titleSlot=slots.defineLayoutSlot(body,{name:'Title',type:'title',index:0,position:{left:65,top:42,width:1150,height:65},style:style(32,C.ink,true)});
const subtitleSlot=slots.defineLayoutSlot(body,{name:'Subtitle',type:'subtitle',index:1,position:{left:65,top:119,width:1150,height:65},style:style(18,C.muted)});
const sourceSlot=slots.defineLayoutSlot(body,{name:'Source',type:'body',index:2,position:{left:65,top:665,width:1110,height:32},style:style(9,C.muted)});
const coverLayout=deck.layouts.add('Academic cover');
const coverTitle=slots.defineLayoutSlot(coverLayout,{name:'Title',type:'title',index:0,position:{left:80,top:165,width:1120,height:100},style:style(46,C.white,true)});
const coverSubtitle=slots.defineLayoutSlot(coverLayout,{name:'Subtitle',type:'subtitle',index:1,position:{left:82,top:300,width:1100,height:100},style:style(28,C.white)});
function text(s,name,value,x,y,w,h,size=20,color=C.ink,bold=false){
 const shape=s.shapes.add({name,geometry:'textbox',position:{left:x,top:y,width:w,height:h},fill:'none',line:{style:'solid',fill:'none',width:0}});
 shape.text=value;shape.text.style=style(size,color,bold);return shape;
}
function page(title,subtitle,source,cues,sources){
 const s=deck.slides.add({layoutId:body.id,background:{fill:C.white}});
 slots.fillLayoutSlot(s,titleSlot,title);slots.fillLayoutSlot(s,subtitleSlot,subtitle);slots.fillLayoutSlot(s,sourceSlot,source);
 s.speakerNotes.text=helpers.makeSpeakerNotesParagraphs({cues,sources});return s;
}
function table(s,values,widths,{y=225,height=330,size=18}={}){
 const t=s.tables.add({rows:values.length,columns:values[0].length,left:65,top:y,width:1150,height,columnWidths:widths,values});
 t.styleOptions={headerRow:true,bandedRows:false};t.borders.assign({style:'solid',fill:C.line,width:1});
 for(let r=0;r<values.length;r++)for(let c=0;c<values[0].length;c++){
  const cell=t.getCell(r,c);cell.fill=r===0?C.ink:C.white;
  cell.text.style={...style(size,r===0?C.white:C.ink,r===0),insets:10,verticalAlignment:'middle'};
 }
 return t;
}
const cover=deck.slides.add({layoutId:coverLayout.id,background:{fill:C.ink}});
slots.fillLayoutSlot(cover,coverTitle,'MarketScreener').text.color=C.white;
slots.fillLayoutSlot(cover,coverSubtitle,'Состояние направления рынка на 1m').text.color=C.white;
text(cover,'Scope','Проектная практика, часть 1',82,450,1100,50,22,C.white);
text(cover,'Team','Докладчик: ____________________',82,520,1100,45,19,'#BFD1DE');
const date=text(cover,'Date','14 декабря 2026',82,582,1100,42,17,'#BFD1DE');date.text.italic=true;
cover.speakerNotes.text=helpers.makeSpeakerNotesParagraphs({cues:['Мы подготовили воспроизводимый компонент, который определяет состояние направления рынка по закрытым минутным свечам. Покажем правило разметки, независимую оценку и работающий сервис.'],sources:['docs/project-report.md','reports/final-summary.json']});

let s=page('Определяем одно из трёх состояний','На входе 64 закрытые свечи, на выходе класс и вероятности','Источник: задание первой части и контракт команды',
 ['Объяснить границу задачи: направление на 1m. Отказ из-за данных не является классом NEUTRAL.'],['docs/contracts.md','schemas/prediction.schema.json']);
table(s,[['Код','Класс','Смысл'],['−1','SELL_HOLD','Устойчивое снижение'],['0','NEUTRAL','Направление не подтверждено'],['1','BUY_HOLD','Устойчивый рост']],[150,330,670],{height:295});
text(s,'Scope note','Интеграция сейчас использует локального тестового получателя',65,565,1150,65,21,C.blue);

s=page('Датасет содержит 8,18 млн наблюдений','243 инструмента, 26 дней октября 2026','Источник: аудит исходного датасета команды',
 ['Все 5698 файлов совпали по SHA-256. Пропуски сохраняем и учитываем явно. Нулевой объём сам по себе не делает свечу ошибочной.'],['reports/data-labels.md','reports/data-audit.json']);
table(s,[['Показатель','Результат'],['CSV с правильным SHA-256','5 698 из 5 698'],['Наблюдения','8 184 077'],['Разрывы между соседними свечами','1 847'],['Свечи с нулевым объёмом','1 497 244']],[780,370],{height:330,size:20});
text(s,'Missing dates','В поставке отсутствуют 16 и 28–31 октября',65,585,1150,45,20,C.muted);

s=page('Метка требует движения и устойчивости','Горизонт 10 минут, порог доходности 0,05%','Источник: зафиксированное определение direction-labels-v1',
 ['Для BUY итоговый close должен вырасти больше порога, а минимум семь следующих закрытий из десяти лежать выше текущего. Для SELL правило симметрично. Будущее используется только в исторических метках.'],['manifests/label-definition.json','reports/data-labels.md']);
text(s,'Panel heading','Направленное состояние',65,235,540,55,25,C.ink,true);
text(s,'Label rule','BUY: доходность выше +0,05%\nSELL: доходность ниже −0,05%\nУстойчивость: минимум 7 из 10 закрытий',65,320,555,210,21);
text(s,'Panel heading','Остальные случаи',690,235,525,55,25,C.ink,true);
text(s,'Label exclusions','NEUTRAL при полном будущем\nНеполная история и разрывы исключаются\nTriple barrier и signal_barrier не используем',690,320,525,235,21);

s=page('Разделили данные по времени','Момент прогноза наступает после закрытия свечи','Источник: конфигурация временного разбиения',
 ['Границы одни для всех инструментов. Purge исключает будущее метки за границей периода, embargo исключает первые десять минут validation и test. Настройки по test не подбирали.'],['configs/split.json','docs/temporal-validation.md','manifests/releases/direction-v1.json']);
table(s,[['Период','Октябрь 2026, UTC','Назначение'],['Train','1–15','Обучение'],['Validation','17–21','Выбор модели'],['Test','22–27','Финальная оценка']],[270,410,470],{height:285,size:21});
text(s,'Boundary rule','Purge по времени доступности метки, embargo 10 минут',65,560,1150,65,21,C.blue);

s=page('Одна функция считает 19 признаков','Одинаковый расчёт в обучении, пакетном прогнозе и сервисе','Источник: схема direction-features-v1 и тесты причинности',
 ['Используем доходности, волатильность, тело и диапазон свечи, относительные объёмы и изменения RD. Тест проверяет, что будущие строки не меняют текущий вектор.'],['manifests/feature-schema.json','src/marketscreener/features.py','tests/test_features_baselines.py']);
text(s,'Panel heading','Признаки прошлого окна',65,235,540,55,25,C.ink,true);
text(s,'Feature groups','Доходности за 1–32 минуты\nРазброс доходностей и форма свечи\nОтносительные объёмы\nRD и его изменения',65,320,540,250,23);
text(s,'Panel heading','Защита от утечки',700,235,515,55,25,C.ink,true);
text(s,'Causality','Только закрытые наблюдения\nПреобразования учатся на train\nПорядок признаков фиксирован\nБудущих меток во входе нет',700,320,515,250,23);

s=page('Сравнили четыре кандидата на CPU','Логистическая регрессия и бустинг, с RD и без RD','Источник: эксперименты команды на validation',
 ['Победителя определяли по Macro F1. При разнице не больше 0,001 учитывали частоту переключений. После выбора зафиксировали модель и параметры baseline.'],['reports/participant-4/experiments.csv','manifests/model-card.json']);
table(s,[['Кандидат','RD','Macro F1','Выбран'],...summary.candidates.map(r=>[r.candidate,r.use_rd?'Да':'Нет',f(r.macro_f1),r.selected?'Да':''])],[560,130,230,230],{height:330,size:19});
text(s,'Selected model','Итог: HistGradientBoostingClassifier, seed 42',65,590,1150,45,21,C.blue);

s=page('Модель лучше baseline на validation',`${n(val.model.expected_examples)} пригодных окон, одинаковый индекс всех методов`,'Источник: независимый оценщик команды, validation 17–21 октября',
 ['При одинаковом покрытии модель даёт более высокий Macro F1, чем частый класс и правило. Это результат выбора решения, который отдельно проверяем на test.'],['reports/model-card.md','manifests/model-card.json','reports/validation/experiment-1/evaluation.json']);
const methods=['model','majority','rules'];
const chart=s.charts.add('bar',{position:{left:90,top:225,width:1100,height:350},categories:['Модель','Частый класс','Правило'],
 series:[{name:'Macro F1, validation',values:methods.map(m=>val[m].covered.macro_f1),fill:C.blue}],
 hasLegend:false,barOptions:{direction:'column',gapWidth:110},
 dataLabels:{showValue:true,position:'outEnd',numberFormatCode:'0.0000',numberFormatSourceLinked:false,textStyle:{fontSize:'20pt',typeface:font}},
 xAxis:{textStyle:{fontSize:'19pt',typeface:font}},
 yAxis:{min:0,max:1,textStyle:{fontSize:'17pt',typeface:font},majorGridlines:{style:'solid',fill:C.line,width:1}},
 chartFill:C.white,plotAreaFill:C.white,chartLine:{style:'solid',fill:'none',width:0},plotAreaLine:{style:'solid',fill:'none',width:0}});
helpers.applyPresentationChartFont(chart,{fontFamily:font});
text(s,'Coverage','Macro F1 от 0 до 1, покрытие всех методов 100%',65,595,1150,40,20,C.muted);

s=page('Финальная оценка на отложенном test',`${n(test.model.expected_examples)} пригодных окон, 22–27 октября 2026 UTC`,'Источник: финальная независимая оценка зафиксированного direction-v1',
 ['Test рассчитали после фиксации модели, кода, определений и конфигураций. В таблице сравниваем те же методы. По результату параметры не меняли.'],['reports/final-evaluation.md','reports/final/direction-v1/evaluation.json','manifests/releases/direction-v1.json']);
table(s,[['Метод','Macro F1','Accuracy','Покрытие'],...methods.map((m,i)=>[['Модель','Частый класс','Правило'][i],f(test[m].covered.macro_f1),f(test[m].end_to_end.accuracy_with_missing_as_wrong),pct(test[m].coverage)])],[460,230,230,230],{height:300,size:21});
text(s,'Holdout note','Параметры и выбранная модель после test сохранены',65,575,1150,55,21,C.blue);

s=page('Анализируем ошибки классов и смены состояния','Test, строки — эталон, столбцы — прогноз','Источник: финальная confusion matrix и метрики состояний',
 ['Диагональ показывает верные ответы. Кроме классификации проверяем ложные переключения и задержку. Частые смены остаются ограничением модели без памяти о предыдущем ответе.'],['reports/final-evaluation.md','docs/metrics.md']);
table(s,[['Эталон / прогноз','SELL_HOLD','NEUTRAL','BUY_HOLD'],...test.model.covered.confusion_matrix.map((r,i)=>[['SELL_HOLD','NEUTRAL','BUY_HOLD'][i],...r.map(n)])],[350,270,260,270],{height:255,size:19});
text(s,'State metrics',`Ложные среди предсказанных смен: ${pct(test.model.state_changes.false_switch_rate)}\nСредняя задержка совпавших смен: ${Number(test.model.state_changes.mean_detection_delay_minutes).toFixed(2).replace('.',',')} мин`,65,535,1150,95,21,C.blue);

s=page('Сервис доставляет результат получателю','HTTP API, версии модели и сохранение в SQLite','Источник: сервис и сквозные проверки команды',
 ['Показать health, ready, прогноз и повтор. Готовый ответ проходит через общий feature builder. При недоступности получателя возвращаем 503, повтор не создаёт дубль. Внешний API ещё ожидается.'],['docs/service.md','docs/demo.md','reports/service-integration.json']);
for(const [i,a,b] of [[0,'Проверка входа','64 закрытые свечи'],[1,'Признаки','Общая функция'],[2,'Модель','direction-v1'],[3,'Получатель','SQLite и дубли']]){
 const x=65+i*290;
 s.shapes.add({name:`Stage ${i+1}`,geometry:'rect',position:{left:x,top:250,width:265,height:170},fill:C.light,line:{style:'solid',fill:C.line,width:1}});
 text(s,`Panel heading ${i+1}`,`${i+1}. ${a}`,x+14,275,237,70,20,C.ink,true);
 text(s,`Stage detail ${i+1}`,b,x+14,365,237,45,17,C.muted);
}
text(s,'Service outcomes','WARMUP / STALE / INVALID: отказ без класса\nСбой доставки: HTTP 503, повтор безопасен\nПроверен локальный получатель, внешний API ожидается',65,470,1150,150,22);

s=page('Полный цикл воспроизводится на CPU','Python 3.12.16, закреплённые зависимости, CPU','Источник: протоколы проверки и релиз команды',
 ['Автоматические тесты проверяют причинность, временные границы, модель, схему и сервис. Реальный replay сверяет одиночный ответ с офлайн-прогнозом. Полный цикл отдельно повторён в новой среде.'],['reports/project-verification.json','manifests/releases/direction-v1.json','docs/handoff.md']);
text(s,'Test count','120',65,235,410,140,78,C.blue,true);
text(s,'Test count label','тестов без пропусков',65,405,500,70,23);
text(s,'Verification details',`23 реальных окна, 20 сверок с CSV\nХеш модели и исходных данных\nЗамороженные определения и код\nПолный цикл: ${summary.full_reproduction_passed?'успешно':'проверка продолжается'}`,660,250,555,260,23);

s=page('Команда из шести человек передаёт часть 1','Разделы имеют владельцев, ограничения сохраняются в отчёте','Источник: распределение работ и итоговый отчёт команды',
 ['Кратко назвать роли команды. Один месяц и различия исторического RD ограничивают переносимость. Для защиты нужно заполнить ФИО, пройти показ и репетицию.'],['docs/team-status.md','docs/project-report.md']);
table(s,[['Роль','Вклад'],['Тимлид','Контракты, оценка, релиз и комплект'],['Данные','Аудит данных и разметка'],['Признаки','Признаки и два baseline'],['Моделирование','Эксперименты и выбранная модель'],['Сервис','Сервис и сквозная интеграция'],['Докладчик','Презентация и основной доклад']],[355,795],{y:220,height:320,size:18});
text(s,'Limitations','Один месяц данных. RD в realtime требует проверки. Вероятности не калиброваны',65,575,1150,65,18,C.muted);

const build=path.join(ROOT,'.build/slides');await fs.mkdir(build,{recursive:true});
const finalized=path.join(ROOT,'.build/finalized');await fs.mkdir(finalized,{recursive:true});
const stamp=Date.now();const candidate=path.join(build,`candidate-${stamp}.pptx`);
await(await PresentationFile.exportPptx(deck)).save(candidate);
const annotationPath=path.join(build,'annotate_sources.py');
const annotation=(await fs.readFile(path.join(ROOT,'scripts/annotate_chart_sources.py'),'utf8'))
 .replace('Source: Independent dataset audit, reports/dataset-summary.json, daily.files. October 2026. Zero files means the day is missing from the supplied archive.',
 'Source: MarketScreener team independent validation evaluation, 17-21 October 2026 UTC. Macro F1 on 1,600,697 eligible windows. manifests/model-card.json and reports/model-card.md.');
await fs.writeFile(annotationPath,annotation);
const annotated=path.join(build,`annotated-${stamp}.pptx`);
execFileSync(PYTHON,[annotationPath,candidate,annotated,font]);
const output=path.join(finalized,`defense-${stamp}.pptx`);
await helpers.finalizePresentation({workspaceDir:ROOT,candidatePath:annotated,finalPath:output,
 pythonExecutable:PYTHON,integrityValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_package_integrity.py'),
 layoutValidatorPath:path.join(SKILL,'container_tools/inspect_presentation_layout_geometry.py'),
 layoutArgs:['--expected-slide-size-emu','12192000,6858000','--validate-bullet-geometry',...[2,3,5,7,9,10,13].flatMap(n=>['--require-native-table-slide',String(n)])],
 requestedContentSlideCount:12,requiredNativeTableOwnerSlides:[2,3,5,7,9,10,13],requiredNativeChartOwnerSlides:[8],
 fontPolicy:{basis:'design',families:[font]},
 verifyArtifactToolImport:true,receiptPath:path.join(build,`validation-${stamp}.json`)});
await fs.mkdir(path.join(ROOT,'deliverables'),{recursive:true});
await fs.copyFile(output,path.join(ROOT,'deliverables/defense-final.pptx'));
for(const [index,slide] of deck.slides.items.entries()){
 const png=await deck.export({slide,format:'png',scale:1.5});
 await fs.writeFile(path.join(build,`slide-${String(index+1).padStart(2,'0')}.png`),new Uint8Array(await png.arrayBuffer()));
}
console.log(JSON.stringify({slides:deck.slides.items.length,font,output:'deliverables/defense-final.pptx'}));
