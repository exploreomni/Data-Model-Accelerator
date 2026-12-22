// No eval, package imports, markup interpolation or system fonts.
#let lessons = json(bytes(sys.inputs.lessons))
#let ink = rgb("#220411")
#let deep = rgb("#4D122C")
#let pink = rgb("#FF5FA2")
#let white = rgb("#FCFCF7")
#let display = "Cal Sans"
#let mono = "IBM Plex Mono"
#let label-text(body) = text(font: mono, size: 8pt, fill: deep, body)
#set document(title: "Data Model Accelerator — Learning Guide", author: "Omni", date: none)
#set page(
  paper: "us-letter", margin: (x: 54pt, top: 64pt, bottom: 55pt), fill: white,
  header: context if counter(page).get().first() > 1 {
    label-text("DATA MODEL ACCELERATOR / LEARNING GUIDE")
  },
  footer: context label-text[DRAFT · SE/AE review required before customer use #h(1fr) #counter(page).display()],
)
#set text(font: "IBM Plex Sans", fill: ink, size: 10.5pt, hyphenate: false, fallback: false)
#set par(leading: 6.5pt, spacing: 11.5pt)
#show heading.where(level: 1): it => block(above: 0pt, below: 20pt, sticky: true,
  text(font: display, weight: "regular", size: 27pt, it.body))
#show heading.where(level: 2): it => block(above: 18pt, below: 11pt, sticky: true,
  text(weight: "medium", size: 16pt, it.body))
#show heading.where(level: 3): it => block(above: 14pt, below: 10pt, sticky: true,
  text(weight: "medium", size: 12.5pt, it.body))
#show link: it => text(fill: deep, underline(it))
#let caption(body) = block(below: 10pt, text(fill: deep, size: 9pt, body))

#let inline(parts) = parts.map(p => {
  if type(p) == str { text(p) }
  else if "code" in p { text(font: mono, size: 9pt, p.code) }
  else if "link" in p {
    link(if p.link.starts-with("#") { label(p.link.slice(1)) } else { p.link }, inline(p.body))
  } else { text(weight: "medium", inline(p.bold)) }
}).join()

#let data-table(rows) = {
  let columns = ((190pt, 314pt), (155pt, 180pt, 169pt), (100pt, 162pt, 120pt, 122pt))
  set text(size: 10pt)
  set par(leading: 5pt)
  table(
    columns: columns.at(rows.first().len() - 2),
    stroke: (rest: none, bottom: 0.35pt + deep), inset: (x: 10pt, y: 7pt),
    fill: (_, y) => if y == 0 { deep },
    table.header(..rows.first().map(c => text(weight: "medium", fill: white, inline(c)))),
    ..rows.slice(1).map(row => row.map(inline)).flatten(),
  )
}

#let panel(lines) = block(width: 100%, inset: (x: 10pt, y: 8pt), stroke: 0.6pt + deep, breakable: false, context {
  set text(font: mono, size: 8.4pt, ligatures: false)
  set par(leading: 5pt)
  for line in lines {
    assert(measure(line).width <= 482pt, message: "Wrap code lines for print")
  }
  lines.join(linebreak())
})

#let render(b) = {
  if "heading" in b { heading(level: b.level, outlined: false, inline(b.heading)) }
  else if "table" in b { block(breakable: false, data-table(b.table)) }
  else if "image" in b { block(sticky: true, image(b.image, width: 100%, alt: b.alt)) }
  else if "code" in b { panel(b.code) }
  else if "quote" in b { block(inset: (x: 14pt, y: 6pt), breakable: false, inline(b.quote)) }
  else if "caption" in b { caption(inline(b.caption)) }
  else if "bullet" in b { par(spacing: 8pt, hanging-indent: 15pt, box(width: 15pt, b.bullet) + inline(b.body)) }
  else { par(inline(b.body)) }
}

#place(top + left, dx: -54pt, dy: -64pt, rect(width: 612pt, height: 198pt, fill: pink, stroke: none))
#place(top + left, image("assets/omni-wordmark.png", width: 106pt, alt: "Omni"))
#v(177pt)
#set par(leading: 13pt, spacing: 14pt)
#text(font: display, size: 40pt)[Turn scattered reporting\
into shared data models.]
#v(21pt)
#text(size: 17pt)[Your self-guided introduction to the\
Data Model Accelerator]
#v(33pt)
#text(weight: "medium", size: 16pt)[Plan the whole migration.\
Deliver complete business domains.]

#set par(leading: 7pt, spacing: 12pt)
Learn what the tool does, explore a fictional Billing domain, review a delivery, and install it in your approved assistant.
#v(22pt)
#text(font: mono, size: 9pt)[DRAFT — requires explicit SE/AE review before sending to customer.]
#caption[Documentation checked #sys.inputs.checked\
Workflow baseline #sys.inputs.revision · Six lessons · Synthetic examples]
#pagebreak()
#set par(leading: 6.5pt, spacing: 11.5pt)

= Choose your starting point <contents>
Read the lessons in order, or jump to the task in front of you. You can learn and review a delivery before installing anything.
#for lesson in lessons {
  block(above: 18pt, below: 18pt, text(size: 16pt, weight: "medium", link(label(lesson.id), lesson.title)))
}
Have a delivery ZIP? Start with lesson 4. Already installed? Verify the selected copy in lesson 5, then launch in lesson 6.

These six lessons match the editable Markdown guide in the repository. Underlined references open source files or official documentation. The optional commerce practice is a separate, smaller review exercise.

#caption[Illustrations explain the workflow. They are not UI screenshots. Synthetic files and local checks do not establish native-host, warehouse or business acceptance.]

#for lesson in lessons {
  pagebreak()
  [#heading(level: 1, lesson.title)#label(lesson.id)]
  for b in lesson.blocks { render(b) }
}
