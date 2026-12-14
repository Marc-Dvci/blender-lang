# Use Blender Lang in an extension

The [scene tools](../extension/blender_lang/scene/tools.py) keep automatic reads separate from changes.
For example, to expose a count of the current selection, add the following alongside the other query tools
after the tool registries and schema helpers are defined.

~~~python
def selection_size(_args):
    return {"count": len(bpy.context.selected_objects)}


QUERIES["selection_size"] = selection_size
TOOL_SPECS.append(
    {
        "name": "selection_size",
        "description": "Count selected objects",
        "inputSchema": _obj({}),
        "outputSchema": _obj({"count": _NUM}),
    }
)
~~~

Rebuild the extension. A panel can now ask for the count and refresh it on demand.

~~~text
root = Stack([count, refresh])
q = Query("selection_size", {}, {count: 0})
count = TextContent("Selected objects " + q.count)
refresh = Button("Update", @Run(q))
~~~

A tool that changes scene data belongs in MUTATIONS. Validate its arguments before modifying data and
return a dictionary. A button can run it using @Run. Read its status, error and data fields in the answer.

## Component map

The [gallery](../extension/blender_lang/examples/gallery.oui) exercises the library. Each group links to its draw functions.

| Components | Behavior |
|---|---|
| [Stack, Separator, Tabs, TabItem, Accordion, AccordionItem, Steps, StepsItem, Carousel, Modal](../extension/blender_lang/render/components/layout.py) | Rows, columns, panels and page controls. Modal stays inside the sidebar. |
| [Card, CardHeader, TextContent, InlineHeader, MarkDownRenderer, Callout, TextCallout, Label, CodeBlock](../extension/blender_lang/render/components/content.py) | Text wraps inside the panel. Markdown uses Blender labels and code uses the text editor. |
| [Image, ImageBlock, ImageGallery](../extension/blender_lang/render/components/content.py) | Preview images depend on access to their web source. |
| [Form, FormControl, Input, TextArea, Select, SelectItem, DatePicker, Slider](../extension/blender_lang/render/components/forms.py) | Blender properties hold field values. TextArea uses a string field. DatePicker validates a typed day. |
| [CheckBoxGroup, CheckBoxItem, SwitchGroup, SwitchItem, RadioGroup, RadioItem, Chips, ChipItem, OptionCards, OptionCard](../extension/blender_lang/render/components/forms.py) | Native choices use the group binding. Switches use check boxes. |
| [Buttons, Button, IconButton](../extension/blender_lang/render/components/buttons.py) | An operator dispatches the action when the answer finishes. |
| [Table, Col, EditableTable](../extension/blender_lang/render/components/tables.py) | Grid rows share column widths. Editable cells use fields. |
| [BarChart, LineChart, AreaChart, RadarChart, PieChart, SingleStackedBarChart, ScatterChart, Series, Slice, ScatterSeries, Point](../extension/blender_lang/render/components/charts.py) | Series, points and slices supply data to their charts. Image plots have no hover targets. |
| [HorizontalBarChart, RadialChart](../extension/blender_lang/render/components/charts.py) | Native progress widgets display the values. |
| [Tag, TagBlock, Icon, EntityList, ListBlock, ListItem](../extension/blender_lang/render/components/data.py) | Rows and labels use the available Blender icons. |
| [Text, BoldText, IconText, ImageText, ImageTextLarge, MetricIndicatorInline, MetricIndicatorWithStrikethrough](../extension/blender_lang/render/components/cards.py) | Compact labels and previews use Blender theme styling. |
| [SnippetCardBlock, SnippetCardItem, OverviewCardBlock, OverviewCardItem, ContextCardBlock, ContextCardItem, CompositeCardBlock, CompositeCardItem, VisualCardBlock, VisualCardItem](../extension/blender_lang/render/components/cards.py) | Boxes combine each item and its action. Carousel mode pages one item at a time. |
| [Prop, ColorWheel, MaterialPreview, MaterialInputs, SceneObject, OperatorButton](../extension/blender_lang/render/components/blender.py) | RNA controls bind to scene data and can be pinned. A control waits for what a button of its answer adds. Buttons require an allowed operator and valid Blender context. |
