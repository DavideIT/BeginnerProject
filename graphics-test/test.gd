extends Node2D
var m=MeshInstance3D.new()
var sample=OS.get_cmdline_user_args()[0]
var f=0
func _ready():
 var camera=Camera3D.new()
 camera.position.z=5.0
 add_child(camera)
 var light=DirectionalLight3D.new()
 light.rotation_degrees=Vector3(-32,26,0)
 add_child(light)
 m.mesh=BoxMesh.new() if sample=="cube" else SphereMesh.new()
 m.scale=Vector3(1.7,1.9,1.4)
 m.visible=sample!="ui"
 add_child(m)
func _process(_dt):
 f+=1
 m.rotation=Vector3(.32+f*.08,.7+.1*f,.02*f)
 queue_redraw()
func _draw():
 for i in 6:
  draw_circle(Vector2(48+i*105,305),21+f*.55,Color.from_hsv(i/6.,.76,.92),true,-1,true)
 draw_rect(Rect2(20,18,40*f,15),Color("68eacc"))
 draw_line(Vector2(25,60),Vector2(30+30*f,90),Color("fc8143"),3,true)
