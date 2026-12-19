#!/usr/bin/env python3
"""Refresh regional calendars; retain the last valid source on failure."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta,timezone
import json
from pathlib import Path
import re
import sys
from urllib.parse import urljoin,urlsplit,parse_qs
from zoneinfo import ZoneInfo
from lxml import html

from import_groetzingen import ROOT,build_dataset,save_dataset,check_review,category,CATEGORIES
from calendar_sources import PUBLISHER_SOURCE_IDS,combine_local_sources,saved_sources
from detail_locations import PARSERS, enrich_locations
from validate_calendar import validate_events

BERLIN=ZoneInfo('Europe/Berlin')
MARKET_TITLE = re.compile(
    r'\b\w*(?:advents|bauern|blumen|christkindles?|floh|frühlings|genuss|glühwein|'
    r'handwerk(?:s|er)?|hexen|kreativ|oster|pyramiden|tannenbaum|trödel|wein|weihnachts|winter|wochen)'
    r'[\s-]*(?:markt|märkte|märktle)\b|\b\w*basar(?:e)?\b|^(?:abgesagt:\s*)?markt\b',
    re.IGNORECASE,
)
SOURCES={
 'durlach':{'id':'durlach','name':'Durlacher.de · Durlacher Kalender','region':'Durlach und Umgebung',
            'url':'https://www.durlacher.de/durlacher-kalender'},
 'weingarten':{'id':'weingarten','name':'Gemeinde Weingarten (Baden)','region':'Weingarten (Baden)',
            'url':'https://www.weingarten-baden.de/freizeit-tourismus/veranstaltungen/seite-1/suche-none'},
 'pfinztal':{'id':'pfinztal','name':'Pfinztal · Gemeindetermine','region':'Pfinztal',
            'url':'https://pfinztal.de/aktuelles-blog/termine-und-veranstaltungen/'},
 'pfinztal-vereine':{'id':'pfinztal-vereine','name':'Pfinztal · Vereinskalender','region':'Pfinztal',
            'url':'https://pfinztal.de/aktuelles-blog/termine-und-veranstaltungen/'},
 'remchingen':{'id':'remchingen','name':'Gemeinde Remchingen','region':'Remchingen',
            'url':'https://www.remchingen.de/veranstaltungen/'},
 'kulturhalle-remchingen':{'id':'kulturhalle-remchingen','name':'Kulturhalle Remchingen','region':'Remchingen',
            'url':'https://www.kulturhalle-remchingen.de/events/'},
 'eki-groetzingen':{'id':'eki-groetzingen','name':'Evangelische Kirche Grötzingen','region':'Grötzingen',
            'url':'https://eki-groetzingen.de/terminkalender/'},
 'walzbachtal':{'id':'walzbachtal','name':'Walzbachtal · Jöhlingen und Wössingen','region':'Walzbachtal',
            'url':'https://www.walzbachtal.de/veranstaltung'},
 'pfinztal-haus-begegnungen':{'id':'pfinztal-haus-begegnungen','name':'Pfinztal · Haus der Begegnungen','region':'Pfinztal-Söllingen',
            'url':'https://pfinztal.de/familie-soziales/familien/haus-der-begegnungen/'},
 'naturfreunde-berghausen':{'id':'naturfreunde-berghausen','name':'NaturFreunde Berghausen','region':'Pfinztal-Berghausen',
            'url':'https://www.naturfreunde-berghausen.de/'},
 'naturfreunde-soellingen':{'id':'naturfreunde-soellingen','name':'NaturFreunde Söllingen','region':'Pfinztal-Söllingen',
            'url':'https://www.naturfreunde-soellingen.de/kalender/'},
 'naturfreunde-groetzingen':{'id':'naturfreunde-groetzingen','name':'NaturFreunde Grötzingen','region':'Grötzingen',
            'url':'https://www.naturfreunde-groetzingen.de/'},
 'waldpaedagogik-karlsruhe':{'id':'waldpaedagogik-karlsruhe','name':'Waldpädagogik Karlsruhe','region':'Karlsruhe und Umgebung',
            'url':'https://www.waldpaedagogik-karlsruhe.de/jahresprogramm'},
 'naturtreff-groetzingen':{'id':'naturtreff-groetzingen','name':'Naturtreff Grötzingen','region':'Grötzingen',
            'url':'https://naturtreff-groetzingen.de/veranstaltungen/'},
 'vhs-karlsruhe-land-pfinztal':{'id':'vhs-karlsruhe-land-pfinztal','name':'vhs Karlsruhe Land · Außenstelle Pfinztal','region':'Pfinztal',
            'url':'https://www.vhs-karlsruhe-land.de/standorte/pfinztal/'},
 'vhs-karlsruhe-land-weingarten':{'id':'vhs-karlsruhe-land-weingarten','name':'vhs Karlsruhe Land · Außenstelle Weingarten','region':'Weingarten (Baden)',
            'url':'https://www.vhs-karlsruhe-land.de/standorte/weingarten/'},
 'vhs-karlsruhe-land-walzbachtal':{'id':'vhs-karlsruhe-land-walzbachtal','name':'vhs Karlsruhe Land · Außenstelle Walzbachtal','region':'Walzbachtal',
            'url':'https://www.vhs-karlsruhe-land.de/standorte/walzbachtal/'},
 'hagsfeld':{'id':'hagsfeld','name':'Bürgerkommission Hagsfeld','region':'Hagsfeld',
            'url':'https://www.hagsfeld.de/termine'},
 'stutensee':{'id':'stutensee','name':'Stadt Stutensee · Veranstaltungskalender','region':'Stutensee und Umgebung',
            'url':'https://www.stutensee.de/veranstaltungen'},
 'bergdoerfer':{'id':'bergdoerfer','name':'Evangelische Gemeinde Bergdörfer','region':'Karlsruhe-Bergdörfer',
            'url':'https://www.bergdoerfer.info/termine-2/'},
 'karlsbad':{'id':'karlsbad','name':'Gemeinde Karlsbad','region':'Karlsbad',
            'url':'https://www.karlsbad.de/eventcalendar?calendar=1&type=ics'},
 'koenigsbach-stein':{'id':'koenigsbach-stein','name':'Gemeinde Königsbach-Stein','region':'Königsbach-Stein',
            'url':'https://www.koenigsbach-stein.de/veranstaltungen/'},
}

def cls(token):return 'contains(concat(" ",normalize-space(@class)," ")," '+token+' ")'
def text(node):return ' '.join(node.text_content().split())
def document(raw):return html.fromstring(raw.decode('utf-8') if isinstance(raw,bytes) else raw)
def only(nodes,label):
    if len(nodes)!=1:raise ValueError(label+': erwartete Struktur fehlt oder ist mehrdeutig')
    return nodes[0]
def dates(value):
    found=re.findall(r'\b\d{2}\.\d{2}\.\d{4}\b',value)
    if not found or len(found)>2:raise ValueError('Datum nicht eindeutig: '+value)
    return [datetime.strptime(d,'%d.%m.%Y').date().isoformat() for d in found]
def clocks(value):
    found=re.findall(r'\b(\d{1,2})[:.](\d{2})\b(?!\.\d)',value)
    result=[]
    for h,m in found:
        value=f'{int(h):02d}:{int(m):02d}';datetime.strptime(value,'%H:%M');result.append(value)
    if len(result)>2:raise ValueError('Uhrzeit nicht eindeutig: '+value)
    return result
def source_url(base,href):
    url=urljoin(base,href)
    if urlsplit(url).scheme!='https' or urlsplit(url).netloc!=urlsplit(base).netloc:
        raise ValueError('Unerwartetes Linkziel')
    return url
from http_client import HttpClient
_HTTP=HttpClient()
def download(url):
    return _HTTP(url)

def event(source,record,stamp):
    start=record['startDate'];end=record.get('endDate') or start
    begin=record.get('startTime');finish=record.get('endTime')
    if begin and finish and end==start and finish<begin and not record.get('endIso'):
        end=(date.fromisoformat(end)+timedelta(days=1)).isoformat()
    if end<start:raise ValueError('Umgekehrter Zeitraum')
    record_id=record['recordId']
    identity=f"{source['id']}-{record_id}"
    # These adapters use one publisher record (or one distinct listing card)
    # per occurrence. A correction to a known record keeps the same identity.
    if source['id'] not in PUBLISHER_SOURCE_IDS:
        identity+=f"-{start}-{(begin or 'unknown').replace(':','')}"
    cat=record.get('categoryKey') or category(record)
    duration=(date.fromisoformat(end)-date.fromisoformat(start)).days
    prov={k:record.get(k) for k in ('url','recordId','title','startDate','endDate','startTime','endTime','dateText','timeText','location','organizer')}
    prov.update({'sourceId':source['id'],'sourceName':source['name'],'reportedTitle':record['title'],
                 'checkedAt':stamp,'endDate':end,'priority':2})
    for field in ('sourcePage','edition','district'):
        if record.get(field):prov[field]=record[field]
    note=record.get('scheduleNote','')
    if duration:note=(note+' Zeitraum laut Quelle; konkrete Öffnungszeiten bitte auf der Originalseite prüfen.').strip()
    return {'id':identity,'sourceId':source['id'],'sourceName':source['name'],
        'title':record['title'],'url':record['url'],'icalUrl':record.get('icalUrl'),'region':record.get('region') or source['region'],'city':None,
        'categoryKey':cat,'category':CATEGORIES.get(cat,{'theater':'Theater & Bühne'}.get(cat,'Stadtleben')),'description':record.get('description') or (('Veranstalter: '+record['organizer']) if record.get('organizer') else ''),
        'organizer':record.get('organizer',''),'location':record.get('location',''),
        'start':record.get('startIso') or datetime.fromisoformat(start+'T'+(begin or '00:00')).replace(tzinfo=BERLIN).isoformat(),
        'end':record.get('endIso') or (datetime.fromisoformat(end+'T'+(finish or '00:00')).replace(tzinfo=BERLIN).isoformat() if finish or end!=start else None),
        'startDate':start,'endDate':end,'startTime':begin,'endTime':finish,'timeKnown':bool(begin),
        'allDay':record.get('allDay',False),'longRunning':record.get('longRunning',duration>=7),'scheduleNote':note,
        'openingSchedule':record.get('openingSchedule'),'openingOccurrences':record.get('openingOccurrences'),
        'status':record.get('status') or ('cancelled' if re.search(r'fällt aus|abgesagt|entfällt',record['title'],re.I) else 'scheduled'),
        'dataQuality':record.get('dataQuality') or ('pdf-table' if source['id']=='pfinztal-vereine' else 'html-calendar'),
        'availability':record.get('availability'),'detailCheckedAt':stamp,'sources':[prov],'conflicts':[]}

def undated_event(source,record,stamp):
    cat=record.get('categoryKey') or category(record)
    return {'id':source['id']+'-'+record['recordId'],'title':record['title'],
        'location':record.get('location',''),'region':record.get('region') or source['region'],
        'organizer':record.get('organizer',''),'dateText':record.get('dateText','Datum unklar'),
        'dateCandidates':record.get('dateCandidates',[]),
        'uncertaintyReason':record.get('uncertaintyReason') or record.get('scheduleNote') or record.get('notes',''),
        'sourceId':source['id'],'sourceName':source['name'],'categoryKey':cat,'category':CATEGORIES[cat],
        'sources':[{'sourceId':source['id'],'sourceName':source['name'],'url':record['url'],
                    'recordId':record['recordId'],'sourcePage':record.get('sourcePage'),
                    'edition':source.get('edition'),'checkedAt':stamp}]}

def snapshot_from_records(source,records,stamp,extra=None):
    extra=extra or {};events=[];undated=[]
    for record in records:
        (events if record.get('startDate') else undated).append(
            event(source,record,stamp) if record.get('startDate') else undated_event({**source,**extra},record,stamp))
    if not events and not undated and not extra.get('allowEmpty'):
        raise ValueError('Keine Termine erkannt; bisherigen Stand beibehalten')
    unique={}
    for e in events:
        if e['id'] in unique and e!=unique[e['id']]:raise ValueError('Mehrdeutige Veranstaltungs-ID')
        unique[e['id']]=e
    events=list(unique.values())
    metadata={**source,'status':'ok','lastAttemptAt':stamp,'lastSuccessAt':stamp,'refreshHours':24,
        'recordCount':len(events)+len(undated),'eventCount':len(events),'undatedCount':len(undated),
        'coverageKind':'html-list','license':None,**extra}
    if events:
        metadata.setdefault('coverageStart',min(e['startDate'] for e in events))
        metadata.setdefault('coverageEnd',max(e['endDate'] for e in events))
    if source['id']=='pfinztal-vereine':metadata.pop('refreshHours',None)
    return {'source':metadata,'events':events,'undatedEvents':undated}

def durlach_entries(raw):
    tree=document(raw);entries=[]
    legacy = '//div[' + cls('nopaginator') + ']'
    current = ('//div[' + cls('frame-type-events2_list') + ']//div['
               + cls('list') + ' and ' + cls('scroll-container') + ']')
    container = only(tree.xpath(legacy + ' | ' + current), 'Durlacher Terminliste')
    parameter = ('tx_events2_events[event]' if 'nopaginator' in container.get('class', '').split()
                 else 'tx_events2_list[event]')
    for node in container.xpath('./p'):
        links=node.xpath('./a[contains(@href,"ereignis")]')
        if not links:continue
        link=only(links,'Durlacher Terminlink');url=source_url(SOURCES['durlach']['url'],link.get('href'))
        query = parse_qs(urlsplit(url).query)
        record_id = only(query.get(parameter, []), 'Durlacher Veranstaltungs-ID')
        value=' '.join(node.xpath('./text()')).strip();days=dates(value)
        entries.append({'url':url,'recordId':record_id,'title':text(link),'startDate':days[0],'endDate':days[-1],'dateText':value})
    if not entries:raise ValueError('Keine Durlacher Termine erkannt; bisherigen Stand beibehalten')
    return entries

def durlach_detail(raw,entry):
    tree=document(raw);box=only(tree.xpath('//div['+cls('tx-events2')+'][h2 and dl]'),'Durlacher Detailseite')
    title=text(only(box.xpath('./h2[1]'),'Durlacher Titel'))
    fields={text(dt):text(only(dt.xpath('following-sibling::dd[1]'),'Durlacher Datenfeld')) for dt in box.xpath('./dl/dt')}
    when=fields.get('Datum / Uhrzeit','');days=dates(when)
    start_day, end_day = entry['startDate'], entry['endDate']
    single_day_in_range = len(days) == 1 and start_day <= days[0] <= end_day
    if days != [start_day, end_day] and not single_day_in_range:
        raise ValueError(
            f"Durlacher Übersicht und Detaildatum widersprechen sich (Termin {entry['recordId']}: "
            f"{start_day} bis {end_day}, Detail: {', '.join(days)})"
        )
    # An ongoing event can link to the current day's hours. Keep those in
    # the source text without treating them as the hours of the full range.
    covers_start = days[0] == start_day
    times = clocks(re.sub(r'\b\d{2}\.\d{2}\.\d{4}\b','',when)) if covers_start else []
    return {**entry,'title':title,'location':fields.get('Veranstaltungsort',''),'organizer':fields.get('Veranstalter',''),
            'startTime':times[0] if times else None,'endTime':times[1] if len(times)>1 else None,
            'timeText':when,'allDay':covers_start and 'ganztägig' in when.lower()}

def weingarten_entries(raw):
    tree=document(raw);entries=[]
    for node in tree.xpath('//*['+cls('hwveranstaltung__record')+']'):
        def field(name):
            values=node.xpath('.//*['+cls('hw_record__'+name)+']/*['+cls('hw_record__value__text')+']')
            return text(only(values,name)) if values else ''
        title=text(only(node.xpath('.//h3['+cls('hw_record__title')+']'),'Weingartener Titel'))
        link=only(node.xpath('.//a['+cls('hw_record__more__show')+']'),'Weingartener Terminlink')
        url=source_url(SOURCES['weingarten']['url'],link.get('href'));record_id=only(re.findall(r'/veranstaltungen/(\d+)/',url),'Weingartener Veranstaltungs-ID')
        date_text=field('date');days=dates(date_text);time_text=field('time');times=clocks(time_text)
        # A closing time by itself is not a known start time.
        end_only=bool(re.match(r'^bis\b',time_text,re.I))
        entries.append({'recordId':record_id,'title':title,'url':url,'dateText':date_text,'timeText':time_text,
            'startDate':days[0],'endDate':days[-1], 'startTime':times[0] if times and not end_only else None,
            'endTime':times[-1] if len(times)>1 or (times and end_only) else None,
            'location':field('simpleLocation'),'organizer':field('organizer'),'allDay':'ganztägig' in time_text.lower()})
    if not entries:raise ValueError('Keine Weingartener Termine erkannt; bisherigen Stand beibehalten')
    return entries

def snapshot_with_locations(source, records, stamp, extra, fetch, previous):
    source_id = source['id']
    details = None
    if source_id in PARSERS:
        today = datetime.fromisoformat(stamp.replace('Z', '+00:00')).astimezone(BERLIN).date().isoformat()
        details = enrich_locations(source_id, records, fetch, stamp, today, previous)
    result = snapshot_from_records(source, records, stamp, extra)
    if details is not None:
        result['detailLocations'] = details
    return result


def carry_pfinztal_year_end(snapshot, previous, stamp):
    """Keep live prior-year rows; the new edition owns its entire year."""
    if not previous:
        return snapshot
    source = snapshot['source']
    cutoff = min(f"{source['editionYear']}-01-01", source['coverageStart'])
    today = datetime.fromisoformat(stamp).astimezone(BERLIN).date().isoformat()
    carry = [event for event in previous['events']
             if event['startDate'] < cutoff and event['endDate'] >= today]
    if carry:
        snapshot['events'] = carry + snapshot['events']
        source.update(eventCount=len(snapshot['events']),
                      recordCount=len(snapshot['events']) + len(snapshot['undatedEvents']),
                      coverageStart=min(event['startDate'] for event in snapshot['events']))
    return snapshot


def fetch_source(source_id,stamp,fetch=download,root=ROOT,previous=None):
    source=SOURCES[source_id]
    if source_id not in ('durlach','weingarten'):
        if source_id in PUBLISHER_SOURCE_IDS:
            from publisher_sources import (naturtreff_records,hagsfeld_records,stutensee_records,
                                           bergdoerfer_records,karlsbad_records,koenigsbach_records,vhs_land_records)
            if source_id=='naturtreff-groetzingen':
                records,extra=naturtreff_records(fetch('https://naturtreff-groetzingen.de/?nt_ics=feed'))
            elif source_id.startswith('vhs-karlsruhe-land-'):
                landing=fetch(source['url']);tree=document(landing)
                branch={'pfinztal':'Pfinztal','weingarten':'Weingarten','walzbachtal':'Walzbachtal'}[source_id.rsplit('-',1)[-1]]
                matches=[a.get('href') for a in tree.xpath('//a[@href]') if '/programm/kw/bereich/suche/' in a.get('href','') and ('kfs_aussenst='+branch) in a.get('href','')]
                route=source_url(source['url'],only(matches,'vhs Karlsruhe Land Außenstellen-Kursliste'))
                records,extra=vhs_land_records(fetch(route),route)
                extra['landingPage']=source['url']
            elif source_id=='hagsfeld':
                records,extra=hagsfeld_records(fetch(source['url']),source['url'])
            elif source_id=='stutensee':
                records,extra=stutensee_records(fetch(source['url']),source['url'],fetch)
            elif source_id=='bergdoerfer':
                records,extra=bergdoerfer_records(fetch(source['url']),source['url'],fetch)
            elif source_id=='karlsbad':
                records,extra=karlsbad_records(fetch(source['url']))
            else:
                records,extra=koenigsbach_records(fetch(source['url']),source['url'],fetch)
        elif source_id.startswith('naturfreunde-'):
            from naturfreunde import fetch_berghausen,fetch_soellingen,fetch_groetzingen_reviewed
            loader={'naturfreunde-berghausen':fetch_berghausen,'naturfreunde-soellingen':fetch_soellingen,
                    'naturfreunde-groetzingen':fetch_groetzingen_reviewed}[source_id]
            records,extra=(loader(fetch,review_file=root/'data/reviewed/naturfreunde-groetzingen.json')
                           if source_id=='naturfreunde-groetzingen' else loader(fetch))
        elif source_id=='remchingen':
            from regional_calendars import fetch_remchingen
            records,extra=fetch_remchingen(fetch)
        elif source_id=='kulturhalle-remchingen':
            from regional_calendars import fetch_kulturhalle
            records,extra=fetch_kulturhalle(fetch)
        elif source_id=='eki-groetzingen':
            from eki_calendar import fetch_records
            records,extra=fetch_records(fetch)
        elif source_id=='walzbachtal':
            from walzbachtal import fetch_records
            records,extra=fetch_records(fetch)
        elif source_id=='waldpaedagogik-karlsruhe':
            from waldpaedagogik import fetch_records
            records,extra=fetch_records(fetch)
        elif source_id=='pfinztal-vereine':
            from pfinztal_pdf import fetch_records
            records,extra=fetch_records(fetch)
            return carry_pfinztal_year_end(snapshot_from_records(source, records, stamp, extra),
                                          previous, stamp)
        else:
            from pfinztal_online import fetch_records
            records,extra=fetch_records(fetch,source_id=source_id)
        return snapshot_with_locations(source,records,stamp,extra,fetch,previous)
    raw=fetch(source['url']);pages=1
    if source_id=='durlach':
        entries=durlach_entries(raw)
        with ThreadPoolExecutor(max_workers=3) as pool:
            records=list(pool.map(lambda e:durlach_detail(fetch(e['url']),e),entries))
        scope='Veröffentlichte Vorschau der Durlacher Kalenderübersicht; kein vollständiger Jahreskalender.'
    else:
        tree=document(raw)
        page_numbers=[int(n) for href in tree.xpath('//a/@href') for n in re.findall(r'/veranstaltungen/seite-(\d+)/suche-none(?:$|[?#])',href)]
        pages=max(page_numbers,default=1)
        if pages>100:raise ValueError('Unerwartet viele Ergebnisseiten; Import bitte prüfen')
        urls=[source['url'].replace('seite-1/','seite-'+str(n)+'/') for n in range(2,pages+1)]
        with ThreadPoolExecutor(max_workers=3) as pool:
            rest=list(pool.map(fetch,urls))
        records=[e for page in [raw,*rest] for e in weingarten_entries(page)]
        scope='Alle '+str(pages)+' zum Abrufzeitpunkt veröffentlichten Ergebnisseiten des Gemeindekalenders.'
    return snapshot_with_locations(source,records,stamp,{'pagesFetched':pages,'coverageNote':scope},fetch,previous)

def refresh(source_id,stamp,previous=None,fetch=download,root=ROOT):
    from http_client import retryable_error

    try:
        snapshot=fetch_source(source_id,stamp,fetch,root,previous)
        validate_events(snapshot['events'],{source_id})
        return snapshot,None
    except Exception as exc:
        message=type(exc).__name__+': '+str(exc)
        if previous is None:return None,message
        retained=json.loads(json.dumps(previous))
        retained['source'].update({'status':'error','lastAttemptAt':stamp,'lastError':message,
                                   'retryableFailure':retryable_error(exc)})
        return retained,message

def build_current(root,stamp):
    base=json.loads((root/'data/karlsruhe-rss.json').read_text())
    from pdf_checks import load_extracts
    pdfs=load_extracts(root)
    # Reuse the actual last PDF import timestamp, not a fictitious fresh review.
    current=json.loads((root/'dist/events.json').read_text())
    pdf_stamp=next((s['lastSuccessAt'] for s in current['sources'] if s['id']=='groetzingen-jahresprogramm'),stamp)
    data=build_dataset(base,pdfs,pdf_stamp,date.fromisoformat(stamp[:10]))
    data['generatedAt']=stamp
    data=combine_local_sources(data,saved_sources(root))
    for event in [*data['events'], *data['undatedEvents']]:
        market_source = any(
            report['sourceId'] == 'kulturhalle-remchingen'
            and urlsplit(report['url']).path.startswith('/events/maerkte/')
            for report in event['sources']
        )
        if market_source or MARKET_TITLE.search(event['title']):
            event.update(categoryKey='maerkte', category='Märkte')
    checks_path=root/'data/source-checks.json'
    if checks_path.exists():
        checks=json.loads(checks_path.read_text())
        for source in data['sources']:
            if source['id'] in checks:source.update(checks[source['id']])
    return data

def main():
    # Preserve the familiar command while sharing the production coordinator.
    from update_calendar import main as update_main
    return update_main()


if __name__=='__main__':
    try:sys.exit(main())
    except Exception as exc:print('Import abgebrochen: '+str(exc),file=sys.stderr);sys.exit(1)
