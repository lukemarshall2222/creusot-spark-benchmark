with Ada.Command_Line;
with Ada.Text_IO; use Ada.Text_IO;
with Binary_Search;

procedure Driver is
   use Binary_Search;

   procedure Emit (Id : String; Values : Integer_Array; Target : Integer) is
   begin
      Put_Line (Id & "=" & Integer'Image (Search (Values, Target)));
   end Emit;

      Empty : constant Integer_Array (0 .. -1) := (others => 0);
   One : constant Integer_Array := (0 => 5);
   Five : constant Integer_Array := (0 => 1, 1 => 3, 2 => 5, 3 => 7, 4 => 9);
   Negative : constant Integer_Array := (0 => -8, 1 => -3, 2 => 0, 3 => 4, 4 => 11);
   Series : Integer_Array (0 .. 1_023);
   Checksum : Integer := 0;
begin
   if Ada.Command_Line.Argument_Count = 1
     and then Ada.Command_Line.Argument (1) = "workload"
   then
      for I in Series'Range loop
         Series (I) := 2 * I - 1_000;
      end loop;
      for Iteration in 1 .. 20_000 loop
         Checksum := Checksum + Search (Series, -1_000);
         Checksum := Checksum + Search (Series, -1);
         Checksum := Checksum + Search (Series, 0);
         Checksum := Checksum + Search (Series, 511);
         Checksum := Checksum + Search (Series, 1_046);
         Checksum := Checksum + Search (Series, 2_048);
      end loop;
      Put_Line ("workload=" & Integer'Image (Checksum));
   else
      Emit ("empty", Empty, 7);
      Emit ("singleton-found", One, 5);
      Emit ("singleton-absent", One, 4);
      Emit ("first", Five, 1);
      Emit ("middle", Five, 5);
      Emit ("last", Five, 9);
      Emit ("below", Five, 0);
      Emit ("gap", Five, 6);
      Emit ("above", Five, 10);
      Emit ("negative", Negative, -3);
   end if;
end Driver;
