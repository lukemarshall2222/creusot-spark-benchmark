with P_Bst_Insert;
procedure Vector_Checks with SPARK_Mode is
   use P_Bst_Insert;
   Root : Tree_Access := null;
begin
   Insert (Root, 4);
   Insert (Root, 2);
   Insert (Root, 6);
   Insert (Root, 1);
   Insert (Root, 3);
   Insert (Root, 5);
   Insert (Root, 7);
   pragma Assert (Is_BST (Root));
   pragma Assert (Contains (Root, 1) and then Contains (Root, 4) and then Contains (Root, 7));
   pragma Assert (not Contains (Root, 0) and then not Contains (Root, 8));
   Insert (Root, 4);
   pragma Assert (Is_BST (Root));
end Vector_Checks;
